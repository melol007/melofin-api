"""Guia de investimentos em PDF."""

import io
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from app.core.config import Settings
from app.main import create_app
from app.modules.reports.education import examples


@pytest.fixture
def client():
    return TestClient(create_app(Settings(environment="test")))


def test_guide_is_a_pdf_with_every_block(client):
    response = client.get("/api/v1/educacao/guia-pdf")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert "melofin-guia-de-investimentos.pdf" in response.headers["content-disposition"]
    text = " ".join(page.extract_text() for page in PdfReader(io.BytesIO(response.content)).pages)
    for expected in ("Selic", "IPCA", "CVM", "FGC", "LCI / LCA", "Checklist", "Não é recomendação"):
        assert expected in text
    flat = " ".join(text.split())
    for expected in ("até 31/12/2026", "a partir de 01/01/2027", "IR retido de 5%", "Lei 15.588/2026"):
        assert expected in flat


def test_examples_follow_the_tax_rules():
    data = examples()
    assert data["tesouro_selic"] == Decimal("113.44")
    assert data["poupanca"] < data["cdb"] < data["tesouro_selic"]
    assert data["basket_next_year"] == Decimal("1045.00")
    assert data["idle_power"] == Decimal("956.94")
