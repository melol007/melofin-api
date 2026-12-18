"""Cotações de demonstração: contrato e rota. Não alimenta nenhum módulo contábil."""

from datetime import datetime
from decimal import Decimal
from functools import lru_cache
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from app.api.contracts import MARKET_CONTRACT
from app.modules.market.quotes import CACHE_SECONDS, TICKERS, Quote, QuoteService

# Valores inventados, redondos de propósito.
DEMO_PRICES = dict(zip(TICKERS, ("10.00", "20.00", "30.00", "40.00"), strict=True))

router = APIRouter(prefix="/market", tags=["market"])


class QuoteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    symbol: str = Field(examples=["PETR4"])
    status: Literal["delayed", "stale", "unavailable", "demo"]
    price: Decimal | None = Field(default=None, examples=["10.00"])
    change_percent: Decimal | None = None
    market_time: datetime | None = None
    age_seconds: int | None = Field(default=None, description="Tempo desde a consulta à fonte")


class QuotesResponse(BaseModel):
    mode: Literal["live_feed", "demonstration"]
    source: str | None = Field(description="Fonte externa; nula no modo demonstração")
    currency: Literal["BRL"] = "BRL"
    cache_seconds: int
    failure: Literal["rate_limited", "source_unavailable", "invalid_response"] | None = None
    quotes: list[QuoteOut]
    notice: str


@lru_cache
def get_quote_service() -> QuoteService:
    return QuoteService()  # um cache por processo


@router.get(
    "/quotes",
    summary="Cotações atrasadas de quatro ações, para demonstração",
    **MARKET_CONTRACT,
)
def market_quotes(
    request: Request, service: Annotated[QuoteService, Depends(get_quote_service)]
) -> QuotesResponse:
    if not request.app.state.settings.market_feed_enabled:
        return QuotesResponse(
            mode="demonstration",
            source=None,
            cache_seconds=0,
            quotes=[
                QuoteOut.model_validate(Quote(symbol, "unavailable")).model_copy(
                    update={"status": "demo", "price": Decimal(price)}
                )
                for symbol, price in DEMO_PRICES.items()
            ],
            notice="Valores fictícios de demonstração; não são cotações.",
        )

    snapshot = service.snapshot()
    return QuotesResponse(
        mode="live_feed",
        source="brapi.dev",
        cache_seconds=CACHE_SECONDS,
        failure=snapshot.failure,
        quotes=[QuoteOut.model_validate(quote) for quote in snapshot.quotes],
        notice=(
            "Cotações atrasadas, apenas informativas; podem estar desatualizadas ou "
            "indisponíveis. Não são recomendação de investimento."
        ),
    )
