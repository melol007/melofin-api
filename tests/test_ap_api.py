"""Integração de POST /api/v1/ap/three-way-match com dados sintéticos."""

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from tests.test_nfe_parser import ISSUER, KEY, nfe_xml
from tests.test_ofx_parser import ofx, trn
from tests.test_zip_safety import make_zip

URL = "/api/v1/ap/three-way-match"
SECRET = "SEGREDO"
XML = nfe_xml().replace("</CNPJ>", f"</CNPJ><xNome>{SECRET}</xNome>", 1).encode()
LEDGER = (
    "data;valor;documento;cnpj;fornecedor\n"
    f"31/01/2026;10,00;123;{ISSUER};{SECRET}\n"
).encode()
STATEMENT = ofx(
    trn(amount="-10.00", extra=f"<MEMO>{SECRET} NF 123\n"),
    trn(amount="-5.00", fitid="A2"),
)
ALL = {"xml_file": ("n.xml", XML), "csv_file": ("t.csv", LEDGER), "ofx_file": ("e.ofx", STATEMENT)}


@pytest.fixture
def client():
    return TestClient(create_app(Settings(environment="test")))


def post(client, files, **form):
    return client.post(URL, files=files, data=form)


def test_three_sources_without_sensitive_values(client):
    response = post(client, ALL)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    for value in (SECRET, ISSUER, KEY):
        assert value not in response.text

    body = response.json()
    assert body["sources"] == ["xml", "csv", "ofx"]
    found = body["invoices"][0]
    assert (found["supplier"], found["amount"], found["settlement"]) == ("ok", "ok", "paid")
    assert found["amount_difference"] == "0.00"
    assert [p["position"] for p in body["unmatched_payments"]] == [2]
    assert body["incomplete"] is False


@pytest.mark.parametrize("missing", ["xml_file", "csv_file", "ofx_file"])
def test_any_one_source_may_be_absent(client, missing):
    files = {name: file for name, file in ALL.items() if name != missing}
    response = post(client, files)
    assert response.status_code == 200
    assert len(response.json()["sources"]) == 2


def test_zip_indexes_follow_the_archive_and_mark_incomplete(client):
    archive = make_zip(("a.xml", b"<lixo"), ("b.xml", XML), ("c.xml", XML))
    body = post(client, {**ALL, "xml_file": ("n.zip", archive)}).json()
    assert body["documents"][0]["error_code"] == "malformed_xml"
    assert [(i["index"], i["duplicate_of"]) for i in body["invoices"]] == [(1, None), (2, 1)]
    assert body["incomplete"] is True


def test_rejected_csv_row_marks_incomplete(client):
    ledger = LEDGER + b"31/01/2026;x;9;1;a\n"
    body = post(client, {**ALL, "csv_file": ("t.csv", ledger)}).json()
    assert body["row_issues"] == [{"source": "csv", "position": 3, "code": "invalid_amount"}]
    assert body["incomplete"] is True


@pytest.mark.parametrize(
    ("files", "status", "code"),
    [
        ({"xml_file": ALL["xml_file"]}, 422, "at_least_two_sources_required"),
        ({}, 422, "at_least_two_sources_required"),
        ({**ALL, "xml_file": ("n.xml", b"<x")}, 422, "malformed_xml"),
        ({**ALL, "ofx_file": ("e.ofx", b"lixo")}, 422, "invalid_header"),
        ({**ALL, "csv_file": ("t.csv", b"a;b\n1;2\n")}, 422, "mapping_required"),
        ({**ALL, "xml_file": ("n.pdf", XML)}, 415, "unsupported_file_type"),
    ],
    ids=["one", "none", "xml", "ofx", "csv", "extension"],
)
def test_errors_use_envelope(client, files, status, code):
    response = post(client, files)
    assert (response.status_code, response.json()["error"]["code"]) == (status, code)


def test_route_is_documented(client):
    operation = client.get("/openapi.json").json()["paths"][URL]["post"]
    assert {"200", "413", "415", "422"} <= set(operation["responses"])


def test_reversals_and_notices_are_exposed(client):
    ledger = LEDGER + f"31/01/2026;-4,00;123;{ISSUER};{SECRET}\n".encode()
    body = post(client, {**ALL, "csv_file": ("t.csv", ledger)}).json()
    assert body["credit_lines"] == [3]
    found = body["invoices"][0]
    assert (found["amount_difference"], found["notices"]) == (
        "-4.00", ["homologation_environment"]
    )
    assert found["document"] == "unverified"
