"""Roteador principal e health checks. Rotas de domínio entram em `api_v1_router`."""

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.api import (
    ap,
    audit,
    education,
    fiscal,
    market,
    market_data,
    pf,
    pf_invoice,
    pf_reports,
    reconciliation,
    rtc,
)
from app.core.config import APP_VERSION


class HealthzResponse(BaseModel):
    status: Literal["ok"] = "ok"
    version: str
    environment: str


class ApiHealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    service: Literal["melofin-api"] = "melofin-api"
    version: str
    api_version: Literal["v1"] = "v1"


api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(fiscal.router)
api_v1_router.include_router(rtc.router)
api_v1_router.include_router(reconciliation.router)
api_v1_router.include_router(audit.router)
api_v1_router.include_router(ap.router)
api_v1_router.include_router(market.router)
api_v1_router.include_router(market_data.router)
api_v1_router.include_router(pf.router)
api_v1_router.include_router(pf_invoice.router)
api_v1_router.include_router(pf_reports.router)
api_v1_router.include_router(education.router)


@api_v1_router.get("/health", tags=["health"], summary="Metadados mínimos de saúde")
async def api_health() -> ApiHealthResponse:
    return ApiHealthResponse(version=APP_VERSION)


root_router = APIRouter()


@root_router.get("/healthz", tags=["health"], summary="Verificação de processo ativo")
async def healthz(request: Request) -> HealthzResponse:
    return HealthzResponse(version=APP_VERSION, environment=request.app.state.settings.environment)


root_router.include_router(api_v1_router)
