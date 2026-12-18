"""Integração de POST /api/v1/audit/journal-anomalies com dados sintéticos."""

import hashlib

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app

URL = "/api/v1/audit/journal-anomalies"
SECRET = "SEGREDO"
LEDGER = (
    "data;valor;conta;fornecedor\n"
    + "".join(f"09/03/2026;{90 + n},00;{SECRET}-{n % 2};{SECRET}\n" for n in range(20))
    + f"14/03/2026;5.000,00;{SECRET}-9;{SECRET}\n"
    + "31/03/2026;abc;x;y\n"
).encode()


@pytest.fixture
def client():
    return TestClient(create_app(Settings(environment="test")))


def post(client, content=LEDGER, name="razao.csv", **form):
    return client.post(URL, files={"file": (name, content)}, data=form)


def codes(body):
    return [finding["code"] for finding in body["findings"]]


def test_returns_exceptions_without_names_or_accounts(client):
    response = post(client)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert SECRET not in response.text

    body = response.json()
    assert body["file_sha256"] == hashlib.sha256(LEDGER).hexdigest()
    assert (body["rows_analyzed"], body["rows_rejected"]) == (21, 1)
    assert body["total_absolute"] == "6990.00"
    assert {"high_amount_outlier", "weekend_entry", "round_amount"} <= set(codes(body))
    # só a conta do valor alto passa de 20% do total (as outras duas ficam perto de 14%)
    assert codes(body).count("account_concentration") == 1
    assert body["row_issues"] == [{"line": 23, "code": "invalid_amount"}]


def test_sample_is_reproducible_by_seed(client):
    first = post(client, seed="7", sample_size="5").json()
    assert first["sample"] == post(client, seed="7", sample_size="5").json()["sample"]
    assert first["sample"] != post(client, seed="8", sample_size="5").json()["sample"]
    assert len(first["sample"]) == 5
    assert first["parameters"]["seed"] == 7


def test_ambiguous_account_column_is_not_evaluated_until_mapped(client):
    content = b"data;valor;conta;account\n31/03/2026;1,00;a;b\n"
    assert "account_concentration" in post(client, content).json()["not_evaluated"]
    mapped = post(client, content, account_column="conta").json()
    assert "account_concentration" in codes(mapped)


@pytest.mark.parametrize(
    ("kwargs", "status", "code"),
    [
        ({"sample_size": "501"}, 422, "validation_error"),
        ({"outlier_threshold": "NaN"}, 422, "validation_error"),
        ({"round_multiple": "0"}, 422, "validation_error"),
        ({"content": b"a;b\n1;2\n"}, 422, "mapping_required"),
        ({"name": "razao.txt"}, 415, "unsupported_file_type"),
    ],
    ids=["sample", "nan", "zero", "mapping", "extension"],
)
def test_errors_use_envelope(client, kwargs, status, code):
    response = post(client, **kwargs)
    assert (response.status_code, response.json()["error"]["code"]) == (status, code)


def test_route_is_documented(client):
    operation = client.get("/openapi.json").json()["paths"][URL]["post"]
    assert {"200", "413", "415", "422"} <= set(operation["responses"])


@pytest.mark.parametrize("multiple", ["1E-30", "0.001", "0.0099"])
def test_round_multiple_below_one_cent_is_refused(client, multiple):
    response = post(client, round_multiple=multiple)
    assert (response.status_code, response.json()["error"]["code"]) == (422, "validation_error")


def test_round_multiple_of_one_cent_is_accepted(client):
    assert post(client, round_multiple="0.01").status_code == 200


def test_oversized_header_is_a_file_error(client):
    content = b"data;valor;" + b"x" * 200_000 + b"\n14/03/2026;1,00;y\n"
    response = post(client, content)
    assert (response.status_code, response.json()["error"]["code"]) == (422, "malformed_csv")
