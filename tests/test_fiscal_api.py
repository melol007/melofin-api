"""Integração de POST /api/v1/fiscal/nfe/analyze com dados sintéticos."""

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from tests.test_nfe_parser import ISSUER, KEY, nfe_xml
from tests.test_zip_safety import make_zip

URL = "/api/v1/fiscal/nfe/analyze"
ORIGIN = "https://melofin.tech"


@pytest.fixture
def client():
    settings = Settings(environment="test", cors_allowed_origins=ORIGIN)
    return TestClient(create_app(settings), headers={"Origin": ORIGIN})


def analyze(client, name, content):
    return client.post(URL, files={"file": (name, content)})


def test_single_xml_reports_findings_without_identifiers(client):
    response = analyze(client, "nota.xml", nfe_xml(values=("0.10", "0.20"), total="0.31"))
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["access-control-allow-origin"] == ORIGIN

    body = response.json()
    assert body["summary"] == {
        "received": 1, "parsed": 1, "rejected": 0, "issues": 0, "findings": 1
    }
    finding = body["documents"][0]["findings"][0]
    assert (finding["expected"], finding["found"]) == ("0.30", "0.31")
    assert body["xsd_validation"] == "not_performed"
    assert body["sefaz_authorization"] == "not_checked"
    assert KEY not in response.text
    assert ISSUER not in response.text


def test_zip_keeps_batch_positions_after_a_rejected_document(client):
    data = make_zip(("ruim.xml", "<x>"), ("1.xml", nfe_xml()), ("2.xml", nfe_xml()))
    body = analyze(client, "lote.zip", data).json()

    assert [d["status"] for d in body["documents"]] == ["rejected", "parsed", "parsed"]
    assert body["documents"][0]["error_code"] == "malformed_xml"
    assert [(f["code"], f["documents"]) for f in body["batch_findings"]] == [
        ("duplicated_access_key", [1, 2])
    ]


def test_long_issue_list_is_truncated_but_counted(client):
    xml = nfe_xml(values=("1.00",) * 101, total="101.00").replace("<NCM>00000000</NCM>", "")
    body = analyze(client, "nota.xml", xml).json()
    document = body["documents"][0]
    assert (len(document["issues"]), document["truncated"]) == (100, True)
    assert body["summary"]["issues"] == 101


@pytest.mark.parametrize(
    ("name", "content", "status", "code"),
    [
        ("a.xml", "<x>", 422, "malformed_xml"),
        ("a.xml", '<?xml version="1.0"?><!DOCTYPE x><x/>', 422, "dtd_forbidden"),
        ("a.csv", "a;b", 415, "unsupported_file_type"),
        ("a.zip", b"PK\x03\x04lixo", 422, "zip_invalid"),
        ("a.zip", make_zip(("../a.xml", "<a/>")), 422, "zip_unsafe_name"),
    ],
    ids=["malformed", "dtd", "extension", "bad-zip", "traversal"],
)
def test_errors_use_envelope(client, name, content, status, code):
    response = analyze(client, name, content)
    assert (response.status_code, response.json()["error"]["code"]) == (status, code)


def test_missing_file(client):
    response = client.post(URL)
    assert response.status_code == 422
    assert response.json()["error"]["details"] == [{"field": "body.file", "code": "missing"}]


def test_route_is_documented(client):
    operation = client.get("/openapi.json").json()["paths"][URL]["post"]
    assert {"200", "413", "415", "422"} <= set(operation["responses"])


def test_huge_item_values_do_not_break_the_route(client):
    huge = "999999999999999"
    xml = nfe_xml().replace("<qCom>1.0000</qCom><vUnCom>10.00</vUnCom>",
                            f"<qCom>{huge}</qCom><vUnCom>{huge}</vUnCom>")
    response = analyze(client, "nota.xml", xml)
    assert response.status_code == 200
    findings = response.json()["documents"][0]["findings"]
    assert "item_amount_mismatch" in [f["code"] for f in findings]
