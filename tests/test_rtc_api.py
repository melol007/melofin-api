"""Integração de POST /api/v1/rtc/check, do XML sintético ao alerta."""

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from tests.test_nfe_parser import ISSUER, KEY, nfe_xml

URL = "/api/v1/rtc/check"


@pytest.fixture
def client():
    return TestClient(create_app(Settings(environment="test")))


def rtc_xml(crt="3", model="55") -> str:
    crt_tag = f"<CRT>{crt}</CRT>" if crt else ""
    return (
        nfe_xml(model=model, values=("1.00", "2.00"), total="3.00")
        .replace("</mod>", "</mod><finNFe>1</finNFe><idDest>1</idDest>")
        .replace("</CNPJ></emit>", f"</CNPJ>{crt_tag}</emit>")
        # só o primeiro item tem o grupo
        .replace("</prod></det>", "</prod><imposto><IBSCBS/></imposto></det>", 1)
    )


def check(client, content, name="nota.xml", **data):
    return client.post(URL, files={"file": (name, content)}, data=data)


@pytest.mark.parametrize("model", ["55", "65"])
def test_reports_items_without_the_group(client, model):
    response = check(client, rtc_xml(model=model))
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"

    body = response.json()
    assert (body["status"], body["item_count"], body["model"]) == ("alerts", 2, model)
    assert (body["reference_date"], body["reference_date_source"]) == ("2026-12-01", "issue_date")
    assert body["context"] == {"crt": "3", "finNFe": "1", "idDest": "1"}

    alert = body["alerts"][0]
    assert (alert["items"], alert["severity"]) == ([2], "human_review_required")
    assert alert["rule"]["source"]["url"].startswith("https://www.nfe.fazenda.gov.br/")
    assert alert["rule"]["source"]["consulted_on"] == "2026-12-16"
    assert KEY not in response.text
    assert ISSUER not in response.text


def test_informed_date_takes_precedence(client):
    body = check(client, rtc_xml(), reference_date="2027-07-01").json()
    assert body["reference_date_source"] == "informed"
    assert (body["status"], body["applied_rules"], body["alerts"]) == (
        "no_applicable_rules", [], []
    )


def test_2027_date_uses_the_second_revision(client):
    body = check(client, rtc_xml(), reference_date="2027-02-01").json()
    assert body["catalog_version"] == "2026.12.18-1"
    rule = body["alerts"][0]["rule"]
    assert (rule["revision"], rule["effective_to"]) == (2, "2027-06-30")
    assert rule["source"]["consulted_on"] == "2026-12-18"


def test_missing_tax_regime_requires_review(client):
    body = check(client, rtc_xml(crt=None)).json()
    assert [a["code"] for a in body["alerts"]] == ["scope_undetermined"]


@pytest.mark.parametrize(
    ("content", "name", "data", "status", "code"),
    [
        ("<x>", "a.xml", {}, 422, "malformed_xml"),
        (rtc_xml(), "a.zip", {}, 415, "unsupported_file_type"),
        (rtc_xml(), "a.xml", {"reference_date": "01/02/2027"}, 422, "validation_error"),
        (
            rtc_xml().replace("-03:00</dhEmi>", "</dhEmi>"),
            "a.xml",
            {},
            422,
            "reference_date_required",
        ),
    ],
    ids=["malformed", "zip", "ambiguous-date", "no-date"],
)
def test_errors_use_envelope(client, content, name, data, status, code):
    response = check(client, content, name, **data)
    assert (response.status_code, response.json()["error"]["code"]) == (status, code)


def test_route_is_documented(client):
    operation = client.get("/openapi.json").json()["paths"][URL]["post"]
    assert {"200", "413", "415", "422"} <= set(operation["responses"])
