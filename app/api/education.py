"""Material didático: um guia em PDF que não recebe nenhum dado."""

from datetime import datetime, timedelta, timezone
from functools import lru_cache

from fastapi import APIRouter, Response

from app.api.contracts import pdf_contract
from app.modules.reports.education import education_guide

router = APIRouter(prefix="/educacao", tags=["educacao"])


@lru_cache(maxsize=1)
def _guide_of(day: str) -> bytes:
    # GET não passa pelo limite por cliente: o PDF é montado uma vez por dia.
    return education_guide()


@router.get("/guia-pdf", summary="Guia Prático de Investimentos para Iniciantes", **pdf_contract())
def guide_pdf() -> Response:
    today = datetime.now(timezone(timedelta(hours=-3))).date().isoformat()
    return Response(
        _guide_of(today),
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="melofin-guia-de-investimentos.pdf"'},
    )
