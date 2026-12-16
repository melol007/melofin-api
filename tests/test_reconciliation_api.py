"""Integração de POST /api/v1/reconciliation/ofx-csv com dados sintéticos."""

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from tests.test_ofx_parser import ofx, trn

URL = "/api/v1/reconciliation/ofx-csv"
SECRET = "SEGREDO"
STATEMENT = ofx(
    trn(amount="-150.00", extra=f"<MEMO>{SECRET} NF 123\n"),
    trn(amount="-9.00", fitid="A2"),
)
LEDGER = f"data;valor;documento;fornecedor\n31/01/2026;-150,00;123;{SECRET}\n".encode()


@pytest.fixture
def client():
    return TestClient(create_app(Settings(environment="test")))


def post(client, ledger=LEDGER, statement=STATEMENT, ofx_name="e.ofx", **data):
    files = {"ofx_file": (ofx_name, statement), "csv_file": ("r.csv", ledger)}
    return client.post(URL, files=files, data=data)


@pytest.mark.parametrize("ofx_name", ["e.ofx", "E.QFX"])
def test_suggests_matches_without_returning_texts(client, ofx_name):
    response = post(client, ofx_name=ofx_name)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert SECRET not in response.text
    assert "000123456" not in response.text  # número da conta

    body = response.json()
    assert body["matches"] == [
        {
            "kind": "one_to_one",
            "basis": "reference",
            "bank": [1],
            "ledger": [2],
            "difference": "0.00",
        }
    ]
    assert body["unmatched_bank"] == [2]
    assert body["bank"][0]["amount"] == "-150.00"


def test_inverted_ledger_and_rejected_rows(client):
    ledger = b"data;valor\n31/01/2026;150,00\n31/01/2026;abc\n"
    body = post(client, ledger, ledger_sign="inverted").json()
    assert body["summary"]["matches"] == 1
    assert body["summary"]["rejected_ledger"] == 1
    assert body["ledger_issues"] == [{"line": 3, "code": "invalid_amount"}]
    assert body["ledger"][0]["amount"] == "150.00"


def test_column_mapping_and_tab_delimiter(client):
    ledger = b"quando\tquanto\n31/01/2026\t-9,00\n"
    body = post(
        client, ledger, date_column="quando", amount_column="quanto", delimiter="tab"
    ).json()
    assert body["matches"][0]["bank"] == [2]


def test_ambiguous_headers_name_the_fields_to_map(client):
    response = post(client, b"quando;quanto\n31/01/2026;1,00\n")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "mapping_required"
    assert [d["field"] for d in response.json()["error"]["details"]] == ["date", "amount"]


@pytest.mark.parametrize(
    ("kwargs", "status", "code"),
    [
        ({"ledger": b"data;valor\n01/02/2026;1,00\n"}, 422, "ambiguous_date_format"),
        ({"statement": b"lixo"}, 422, "invalid_header"),
        ({"ofx_name": "e.pdf"}, 415, "unsupported_file_type"),
        ({"window_days": "99"}, 422, "validation_error"),
        ({"ledger_sign": "talvez"}, 422, "validation_error"),
    ],
    ids=["date", "ofx", "extension", "window", "sign"],
)
def test_errors_use_envelope(client, kwargs, status, code):
    response = post(client, **kwargs)
    assert (response.status_code, response.json()["error"]["code"]) == (status, code)


def test_route_is_documented(client):
    operation = client.get("/openapi.json").json()["paths"][URL]["post"]
    assert {"200", "413", "415", "422"} <= set(operation["responses"])
