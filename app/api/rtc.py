"""Rota da RTC: só HTTP e montagem da resposta."""

from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, File, Form, Request, UploadFile
from starlette.concurrency import run_in_threadpool

from app.core.errors import AppError, ErrorResponse
from app.core.uploads import read_upload
from app.modules.fiscal.nfe_parser import NFeParseError, parse_nfe
from app.modules.rtc.engine import Catalog, evaluate, load_catalog
from app.modules.rtc.facts import facts_from_nfe
from app.schemas.rtc import AlertOut, RTCCheckResponse, RuleOut

CATALOG_PATH = Path(__file__).resolve().parents[1] / "rules" / "rtc" / "catalog.json"

router = APIRouter(prefix="/rtc", tags=["rtc"])


@lru_cache
def get_catalog() -> Catalog:
    return load_catalog(CATALOG_PATH.read_bytes())


def _check(data: bytes, reference_date: date | None) -> RTCCheckResponse:
    try:
        document = parse_nfe(data)
    except NFeParseError as exc:
        raise AppError(422, exc.code, "XML não pôde ser analisado.") from None

    source = "informed"
    if reference_date is None:
        if document.issued_at is None:
            raise AppError(
                422,
                "reference_date_required",
                "XML sem data de emissão válida: informe reference_date.",
            )
        reference_date, source = document.issued_at.date(), "issue_date"

    facts = facts_from_nfe(document)
    result = evaluate(get_catalog(), facts, reference_date)
    return RTCCheckResponse(
        catalog_version=result.catalog_version,
        reference_date=reference_date,
        reference_date_source=source,
        model=document.model,
        context=dict(facts.context),
        item_count=len(document.items),
        status=result.status,
        applied_rules=[RuleOut.model_validate(rule) for rule in result.applied_rules],
        alerts=[
            AlertOut(
                code=alert.code,
                severity=alert.severity,
                items=list(alert.items),
                message=alert.rule.message,
                rule=RuleOut.model_validate(alert.rule),
            )
            for alert in result.alerts
        ],
    )


@router.post(
    "/check",
    summary="Alertas da Reforma Tributária do Consumo para uma NF-e/NFC-e",
    responses={code: {"model": ErrorResponse} for code in (413, 415, 422)},
)
async def check_rtc(
    request: Request,
    file: Annotated[UploadFile, File(description="XML de NF-e ou NFC-e, leiaute 4.00")],
    reference_date: Annotated[
        date | None, Form(description="Data do fato gerador; padrão: data de emissão")
    ] = None,
) -> RTCCheckResponse:
    upload = await read_upload(
        file,
        allowed_extensions=(".xml",),
        max_bytes=request.app.state.settings.max_upload_bytes,
    )
    return await run_in_threadpool(_check, upload.data, reference_date)
