"""Relatórios em PDF: conteúdo conferido lendo o texto do próprio arquivo."""

import io
import zipfile
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pypdf import PdfReader

from app.api.examples import JSON_REQUESTS, REQUESTS
from app.core.config import Settings
from app.main import create_app
from app.modules.reports import document


@pytest.fixture
def client():
    return TestClient(create_app(Settings(environment="test")))


def text_of(content: bytes) -> tuple[str, int]:
    reader = PdfReader(io.BytesIO(content))
    text = " ".join(page.extract_text() for page in reader.pages)
    return " ".join(text.split()), len(reader.pages)  # ignora as quebras de linha


def invoice_files(content: str | None = None):
    name, example = REQUESTS["invoice"]["files"]
    return [("files", (name, (content or example).encode()))]


def check(response, filename):
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"] == f'attachment; filename="{filename}"'
    assert response.headers["cache-control"] == "no-store"
    assert response.content.startswith(b"%PDF-")
    return text_of(response.content)


def test_financing_report_has_the_recalculated_numbers(client):
    response = client.post("/api/v1/pf/financiamento/pdf", json=JSON_REQUESTS["financing"])
    text, pages = check(response, "melofin-financiamento.pdf")
    for expected in ("Simulação de financiamento", "R$ 1.200,00", "R$ 408,03", "SAC: parcelas",
                     "não é aprovação de crédito", "Página 1 de", "regras "):  # fmt: skip
        assert expected in text


def test_long_schedule_is_paginated_with_the_header_repeated(client):
    body = {**JSON_REQUESTS["financing"], "asset_value": "500000.00", "term_months": 420}
    text, pages = check(client.post("/api/v1/pf/financiamento/pdf", json=body),
                        "melofin-financiamento.pdf")  # fmt: skip
    assert pages > 10
    assert text.count("Amortização") > 10
    assert f"Página {pages} de {pages}" in text


def test_goals_report_names_rates_and_sources(client):
    response = client.post("/api/v1/pf/metas/pdf", json=JSON_REQUESTS["goals"])
    text, _ = check(response, "melofin-meta.pdf")
    for expected in ("Tesouro Selic", "R$ 2.527,71", "Selic informada", "10% a.a.",
                     "planalto.gov.br", "não são promessa"):  # fmt: skip
        assert expected in text


def test_invoice_report_uses_the_same_analysis(client):
    response = client.post(
        "/api/v1/pf/fatura/pdf", files=invoice_files(), data={"monthly_budget": "100"}
    )
    text, _ = check(response, "melofin-fatura.pdf")
    for expected in ("Raio-X da fatura", "R$ 429,80", "Alimentação", "NETFLIX.COM", "parc. 2/3",
                     "Orçamento", "acima"):  # fmt: skip
        assert expected in text


def test_hostile_description_stays_as_text(client):
    content = "data;descricao;valor\n13/11/2026;A) Tj (B\\ <b>x</b> 漢;10,00"
    text, _ = check(client.post("/api/v1/pf/fatura/pdf", files=invoice_files(content)),
                    "melofin-fatura.pdf")  # fmt: skip
    assert "A) Tj (B\\ <b>x</b> ?" in text


@pytest.mark.parametrize(
    ("path", "body", "code"),
    [
        ("financiamento", {**JSON_REQUESTS["financing"], "term_months": 0}, "validation_error"),
        ("financiamento", {**JSON_REQUESTS["financing"], "down_payment": "1500.00"},
         "down_payment_too_high"),
        ("metas", {**JSON_REQUESTS["goals"], "rates": {}}, "no_scenario"),
    ],
)  # fmt: skip
def test_report_errors_are_the_same_json_envelope(client, path, body, code):
    response = client.post(f"/api/v1/pf/{path}/pdf", json=body)
    assert (response.status_code, response.json()["error"]["code"]) == (422, code)


def test_reports_are_documented_as_pdf(client):
    paths = client.get("/openapi.json").json()["paths"]
    for name in ("financiamento", "metas", "fatura"):
        responses = paths[f"/api/v1/pf/{name}/pdf"]["post"]["responses"]
        assert list(responses["200"]["content"]) == ["application/pdf"]
        assert {"413", "422", "429", "500"} <= set(responses)


def test_goals_report_has_the_action_plan_when_the_target_is_missed(client):
    body = {**JSON_REQUESTS["goals"], "target_amount": "20000.00", "months": 12}
    scenario = client.post("/api/v1/pf/metas", json=body).json()["scenarios"][0]
    plan = scenario["action_plan"]
    assert scenario["target_reached"] is False
    assert float(plan["shortfall"]) == pytest.approx(20000 - float(scenario["net_balance"]))
    assert float(plan["required_contribution"]) > float(body["monthly_contribution"])
    assert plan["months_needed"] > body["months"]
    # O aporte sugerido cumpre a meta no prazo.
    again = {**body, "monthly_contribution": plan["required_contribution"]}
    redone = client.post("/api/v1/pf/metas", json=again).json()["scenarios"][0]
    assert redone["target_reached"] is True and redone["action_plan"] is None
    text, _ = check(client.post("/api/v1/pf/metas/pdf", json=body), "melofin-meta.pdf")
    for expected in ("MeloFin Tech", "Plano de ação", "Faltam R$", "Evolução patrimonial"):
        assert expected in text


def test_logo_paths_are_fully_understood():
    for data in (document.logo.WORDMARK, document.logo.TLD):
        commands = list(document._path_commands(data))
        assert commands[0][0] == "M" and commands[-1][0] == "Z"
        xs = [value for c in commands if c[0] != "Z" for value in c[1::2]]
        ys = [value for c in commands if c[0] != "Z" for value in c[2::2]]
        assert 166 <= min(xs) and max(xs) <= 735 and 82 <= min(ys) and max(ys) <= 178


def test_invoice_with_income_in_json_pdf_and_excel(client):
    content = "data;descricao;valor\n13/11/2026;SUPERMERCADO FICTICIO;600,00\n" \
              "14/11/2026;CINEMA FICTICIO;400,00\n15/11/2026;=HYPERLINK(1);10,00"
    send = {"files": invoice_files(content), "data": {"monthly_income": "2000.00"}}
    analysis = client.post("/api/v1/pf/fatura", **send).json()["income_analysis"]
    assert analysis["committed_percent"] == "50.50"
    status = {c["name"]: c["status"] for c in analysis["categories"]}
    assert status["alimentacao"] == "atencao" and status["lazer"] == "atencao"
    assert {g["name"] for g in analysis["groups"]} == {"essenciais", "estilo_de_vida", "poupanca"}
    text, _ = check(client.post("/api/v1/pf/fatura/pdf", **send), "melofin-fatura.pdf")
    assert "Fatura x renda mensal" in text and "50,50%" in text

    response = client.post("/api/v1/pf/fatura/excel", **send)
    assert response.status_code == 200
    assert response.headers["content-disposition"] == 'attachment; filename="melofin-fatura.xlsx"'
    book = load_workbook(io.BytesIO(response.content))
    assert book.sheetnames == ["Resumo & Dinâmica", "Lançamentos Detalhados"]
    summary, rows = book.worksheets
    formulas = [c.value for row in summary.iter_rows() for c in row if str(c.value).startswith("=")]
    assert any("SUMIF(" in f for f in formulas) and any("COUNTIF(" in f for f in formulas)
    assert rows.freeze_panes == "A2" and "Lancamentos" in rows.tables
    hostile = [c for c in rows["B"] if c.value == "=HYPERLINK(1)"]
    assert hostile and hostile[0].data_type == "s"
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert sum(n.startswith("xl/charts/chart") for n in archive.namelist()) == 2


def test_invoice_without_income_has_no_analysis(client):
    body = client.post("/api/v1/pf/fatura", files=invoice_files()).json()
    assert body["income_analysis"] is None
    assert client.post("/api/v1/pf/fatura/excel", files=invoice_files()).status_code == 200


def test_text_helpers():
    assert document.money(document.Decimal("1234567.5")) == "R$ 1.234.567,50"
    assert document.clean("a\x00b\n漢") == "a b ?"
    assert document.text_width(document.fit("M" * 100, 8, 50), 8) <= 50
    assert all(document.text_width(line, 9) <= 100 for line in document.wrap("abc " * 80, 9, 100))


def test_generation_time_is_shown_in_brasilia():
    report = document.Report("Teste", "v1", datetime(2026, 12, 19, 1, 30, tzinfo=UTC))
    text, _ = text_of(report.render())
    assert "Gerado em 18/12/2026 22:30 (Brasília)" in text
