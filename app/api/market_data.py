"""Moedas, indicadores e ações. Só consulta e rotulagem: não há recomendação."""

from decimal import Decimal
from functools import lru_cache
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request

from app.api.contracts import get_contract
from app.core.config import get_settings
from app.modules.market import providers
from app.modules.market.feed import Feed, Item
from app.schemas.market import (
    CurrenciesResponse,
    CurrencyOut,
    IndicatorOut,
    IndicatorsResponse,
    StockOut,
    StocksResponse,
)

# (validade do cache, idade máxima de um valor antigo), em segundos
CURRENCY_CACHE = (5 * 60, 24 * 60 * 60)
INDICATOR_CACHE = (6 * 60 * 60, 7 * 24 * 60 * 60)
STOCK_CACHE = (12 * 60 * 60, 36 * 60 * 60)  # o plano gratuito tem cota mensal

_NOTICE = "Apenas informativo; pode estar atrasado ou indisponível. Não é recomendação."
_DEMO_NOTICE = "Valores fictícios de demonstração; não são dados de mercado."

router = APIRouter(prefix="/market", tags=["market"])


@lru_cache
def get_currency_feed() -> Feed:
    ttl, stale = CURRENCY_CACHE
    token = get_settings().awesomeapi_token
    fetch = providers.currencies_fetcher(token.get_secret_value() if token else None)
    return Feed(tuple(providers.CURRENCIES), fetch, ttl=ttl, max_stale=stale)


@lru_cache
def get_indicator_feed() -> Feed:
    ttl, stale = INDICATOR_CACHE
    return Feed(tuple(providers.SERIES), providers.indicators_fetcher(), ttl=ttl, max_stale=stale)


@lru_cache
def get_stock_feed() -> Feed:
    ttl, stale = STOCK_CACHE
    token = get_settings().brapi_token
    value = token.get_secret_value() if token else None
    keys = providers.STOCKS if value else providers.SANDBOX_STOCKS
    return Feed(keys, providers.stocks_fetcher(value), ttl=ttl, max_stale=stale)


def _status(item: Item, fresh: str) -> str:
    if item.value is None:
        return "unavailable"
    return "stale" if item.stale else fresh


def _cached(item: Item) -> dict[str, Any]:
    return {"fetched_at": item.fetched_at, "age_seconds": item.age_seconds}


def _currency(code: str, **values: Any) -> CurrencyOut:
    kind = "crypto" if code in providers.CRYPTO else "currency"
    return CurrencyOut(symbol=code, name=providers.CURRENCIES[code], kind=kind, **values)


def _indicator(key: str, **values: Any) -> IndicatorOut:
    series = providers.SERIES[key]
    return IndicatorOut(id=key, name=series.name, sgs_code=series.code, unit=series.unit, **values)


def demo_currencies() -> CurrenciesResponse:
    prices = ("5.00", "6.00", "7.00", "100000.00", "10000.00")
    return CurrenciesResponse(
        mode="demonstration",
        source=None,
        cache_seconds=0,
        notice=_DEMO_NOTICE,
        items=[
            _currency(code, status="demo", bid=Decimal(price), ask=Decimal(price))
            for code, price in zip(providers.CURRENCIES, prices, strict=True)
        ],
    )


def demo_indicators() -> IndicatorsResponse:
    values = ("10.00", "9.90", "0.50", "5.00", "0.10")
    return IndicatorsResponse(
        mode="demonstration",
        source=None,
        cache_seconds=0,
        notice=_DEMO_NOTICE,
        items=[
            _indicator(key, status="demo", value=Decimal(value))
            for key, value in zip(providers.SERIES, values, strict=True)
        ],
    )


def demo_stocks() -> StocksResponse:
    return StocksResponse(
        mode="demonstration",
        source=None,
        cache_seconds=0,
        token_configured=False,
        notice=_DEMO_NOTICE,
        items=[
            StockOut(symbol=symbol, status="demo", price=Decimal(10 * position))
            for position, symbol in enumerate(providers.STOCKS, start=1)
        ],
    )


@router.get(
    "/currencies",
    summary="Moedas e cripto em reais, com atraso",
    **get_contract(demo_currencies()),
)
def currencies(
    request: Request, feed: Annotated[Feed, Depends(get_currency_feed)]
) -> CurrenciesResponse:
    if not request.app.state.settings.fx_feed_enabled:
        return demo_currencies()
    items, failure = feed.snapshot()
    out = []
    for item in items:
        rate = item.value
        values = {} if rate is None else {
            "bid": rate.bid,
            "ask": rate.ask,
            "change_percent": rate.change_percent,
            "provider_time": rate.provider_time,
        }  # fmt: skip
        status = _status(item, "delayed")
        out.append(_currency(item.key, status=status, **values, **_cached(item)))
    return CurrenciesResponse(
        mode="live_feed",
        source="AwesomeAPI",
        cache_seconds=feed.ttl,
        failure=failure,
        notice=_NOTICE,
        items=out,
    )


@router.get(
    "/indicators",
    summary="Selic, CDI, IPCA e TR publicados pelo Banco Central",
    **get_contract(demo_indicators()),
)
def indicators(
    request: Request, feed: Annotated[Feed, Depends(get_indicator_feed)]
) -> IndicatorsResponse:
    if not request.app.state.settings.indicators_feed_enabled:
        return demo_indicators()
    items, failure = feed.snapshot()
    out = []
    for item in items:
        point = item.value
        values = {} if point is None else {
            "value": point.value,
            "reference_date": point.reference_date,
        }  # fmt: skip
        status = _status(item, "published")
        out.append(_indicator(item.key, status=status, **values, **_cached(item)))
    return IndicatorsResponse(
        mode="live_feed",
        source="Banco Central do Brasil, SGS (ODbL)",
        cache_seconds=feed.ttl,
        failure=failure,
        notice=_NOTICE,
        items=out,
    )


@router.get(
    "/stocks",
    summary="Principais ações da B3, com atraso",
    **get_contract(demo_stocks()),
)
def stocks(request: Request, feed: Annotated[Feed, Depends(get_stock_feed)]) -> StocksResponse:
    if not request.app.state.settings.market_feed_enabled:
        return demo_stocks()
    snapshot, failure = feed.snapshot()
    by_symbol = {item.key: item for item in snapshot}
    out = []
    for symbol in providers.STOCKS:
        item = by_symbol.get(symbol, Item(symbol, None))  # fora da lista sem token
        price = item.value
        values = {} if price is None else {
            "price": price.price,
            "change_percent": price.change_percent,
            "market_time": price.market_time,
        }  # fmt: skip
        status = _status(item, "delayed")
        out.append(StockOut(symbol=symbol, status=status, **values, **_cached(item)))
    return StocksResponse(
        mode="live_feed",
        source="brapi.dev",
        cache_seconds=feed.ttl,
        failure=failure,
        token_configured=len(feed.keys) == len(providers.STOCKS),
        notice=_NOTICE,
        items=out,
    )
