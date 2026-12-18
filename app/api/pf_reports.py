"""Relatórios em PDF. Recebem a mesma entrada das análises e recalculam tudo no servidor."""

from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.api.contracts import pdf_contract
from app.api.pf import plan_goal, simulate_financing
from app.api.pf_invoice import analyze_invoice
from app.modules.reports.excel import invoice_workbook
from app.modules.reports.pf import financing_report, goals_report, invoice_report
from app.schemas.pf import FinancingRequest, GoalRequest
from app.schemas.pf_invoice import InvoiceResponse

router = APIRouter(prefix="/pf", tags=["relatorios"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _pdf(content: bytes, name: str) -> Response:
    return Response(
        content,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="melofin-{name}.pdf"'},
    )


@router.post("/financiamento/pdf", summary="Relatório da simulação", **pdf_contract())
def financing_pdf(request: FinancingRequest) -> Response:
    return _pdf(financing_report(request, simulate_financing(request)), "financiamento")


@router.post("/metas/pdf", summary="Relatório do planejamento de meta", **pdf_contract())
def goals_pdf(request: GoalRequest) -> Response:
    return _pdf(goals_report(request, plan_goal(request)), "meta")


@router.post("/fatura/pdf", summary="Relatório do Raio-X da fatura", **pdf_contract())
def invoice_pdf(data: Annotated[InvoiceResponse, Depends(analyze_invoice)]) -> Response:
    return _pdf(invoice_report(data), "fatura")


@router.post(
    "/fatura/excel",
    summary="Planilha do Raio-X da fatura",
    **{
        **pdf_contract(),
        "responses": {
            **pdf_contract()["responses"],
            200: {"description": "Planilha .xlsx", "content": {XLSX: {}}},
        },
    },
)
def invoice_excel(data: Annotated[InvoiceResponse, Depends(analyze_invoice)]) -> Response:
    return Response(
        invoice_workbook(data),
        media_type=XLSX,
        headers={"Content-Disposition": 'attachment; filename="melofin-fatura.xlsx"'},
    )
