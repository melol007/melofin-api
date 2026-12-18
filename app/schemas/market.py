"""Contratos das rotas de mercado (a rota /quotes mantém o contrato em app/api/market.py)."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

Failure = Literal["rate_limited", "source_unavailable", "invalid_response"]
Mode = Literal["live_feed", "demonstration"]


class _Feed(BaseModel):
    mode: Mode
    source: str | None = Field(description="Fonte externa; nula no modo demonstração")
    cache_seconds: int
    failure: Failure | None = None
    notice: str


class _Cached(BaseModel):
    fetched_at: datetime | None = Field(default=None, description="Quando a API consultou a fonte")
    age_seconds: int | None = None


class CurrencyOut(_Cached):
    symbol: str
    name: str
    kind: Literal["currency", "crypto"]
    status: Literal["delayed", "stale", "unavailable", "demo"]
    bid: Decimal | None = None
    ask: Decimal | None = None
    change_percent: Decimal | None = None
    provider_time: datetime | None = Field(default=None, description="Hora informada pela fonte")


class CurrenciesResponse(_Feed):
    currency: Literal["BRL"] = "BRL"
    items: list[CurrencyOut]


class IndicatorOut(_Cached):
    id: str
    name: str
    sgs_code: int
    unit: str
    status: Literal["published", "stale", "unavailable", "demo"]
    value: Decimal | None = None
    reference_date: date | None = Field(default=None, description="Data de referência da série")


class IndicatorsResponse(_Feed):
    items: list[IndicatorOut]


class StockOut(_Cached):
    symbol: str
    status: Literal["delayed", "stale", "unavailable", "demo"]
    price: Decimal | None = None
    change_percent: Decimal | None = None
    market_time: datetime | None = None


class StocksResponse(_Feed):
    currency: Literal["BRL"] = "BRL"
    token_configured: bool = Field(description="Sem token, só as quatro ações de teste da fonte")
    items: list[StockOut]
