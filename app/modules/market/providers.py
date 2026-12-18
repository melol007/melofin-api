"""Fontes: AwesomeAPI (moedas e cripto), BCB SGS (indicadores) e brapi (ações)."""

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from app.modules.market.feed import Fetched, http_get
from app.modules.market.quotes import Price, SourceError, parse_brapi

Get = Callable[..., bytes]
_BRASILIA = timezone(timedelta(hours=-3))

CURRENCIES = {
    "USD": "Dólar americano",
    "EUR": "Euro",
    "GBP": "Libra esterlina",
    "BTC": "Bitcoin",
    "ETH": "Ethereum",
}
CRYPTO = ("BTC", "ETH")
AWESOME_URL = "https://economia.awesomeapi.com.br/json/last/" + ",".join(
    f"{code}-BRL" for code in CURRENCIES
)


@dataclass(frozen=True)
class Series:
    code: int
    name: str
    unit: str
    daily: bool  # diária: consulta por intervalo, para não trazer data futura


SERIES = {
    "selic_target": Series(432, "Meta Selic", "% a.a.", True),
    "cdi": Series(4389, "CDI anualizado (base 252)", "% a.a.", True),
    "ipca_month": Series(433, "IPCA no mês", "% no mês", False),
    "ipca_12m": Series(13522, "IPCA em 12 meses", "% em 12 meses", False),
    "tr": Series(226, "TR do período iniciado na data", "% no período", True),
}
SGS_URL = "https://api.bcb.gov.br/dados/serie/bcdata.sgs.{code}/dados"

STOCKS = (
    "PETR4", "VALE3", "ITUB4", "BBDC4", "BBAS3", "ABEV3", "WEGE3", "B3SA3", "RENT3", "MGLU3",
)  # fmt: skip
SANDBOX_STOCKS = ("PETR4", "MGLU3", "VALE3", "ITUB4")  # liberadas sem token
BRAPI_URL = "https://brapi.dev/api/v2/stocks/quote?symbols="
STOCKS_DEADLINE_SECONDS = 10


@dataclass(frozen=True)
class Rate:
    bid: Decimal
    ask: Decimal
    change_percent: Decimal | None
    provider_time: datetime


@dataclass(frozen=True)
class Indicator:
    value: Decimal
    reference_date: date


def _number(value: object) -> Decimal | None:
    try:
        number = Decimal(value) if isinstance(value, str) else None
    except InvalidOperation:
        return None
    return number if number is not None and number.is_finite() else None


def parse_currencies(data: bytes) -> dict[str, Rate]:
    try:
        payload = json.loads(data)
        rates = {}
        for code in CURRENCIES:
            item = payload.get(f"{code}BRL")
            if item is None or item.get("codein") != "BRL":
                continue
            bid, ask = _number(item.get("bid")), _number(item.get("ask"))
            if bid and ask and bid > 0 and ask > 0:
                rates[code] = Rate(
                    bid,
                    ask,
                    _number(item.get("pctChange")),
                    datetime.fromtimestamp(int(item["timestamp"]), UTC),
                )
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, OSError,
            RecursionError):  # fmt: skip
        raise SourceError("invalid_response") from None
    if not rates:
        raise SourceError("invalid_response")
    return rates


def currencies_fetcher(token: str | None, get: Get = http_get) -> Callable[[], Fetched]:
    headers = {"x-api-key": token} if token else {}
    return lambda: Fetched(parse_currencies(get(AWESOME_URL, headers)))


def parse_series(data: bytes) -> Indicator:
    """Último ponto da série."""
    try:
        last = json.loads(data)[-1]
        value = _number(last["valor"])
        reference = datetime.strptime(last["data"], "%d/%m/%Y").date()
    except (ValueError, KeyError, TypeError, IndexError, RecursionError):
        raise SourceError("invalid_response") from None
    if value is None:
        raise SourceError("invalid_response")
    return Indicator(value, reference)


def series_url(series: Series, today: date) -> str:
    base = SGS_URL.format(code=series.code)
    if not series.daily:
        return base + "/ultimos/1?formato=json"
    start = today - timedelta(days=15)
    return f"{base}?formato=json&dataInicial={start:%d/%m/%Y}&dataFinal={today:%d/%m/%Y}"


def indicators_fetcher(
    get: Get = http_get, today: Callable[[], date] = lambda: datetime.now(_BRASILIA).date()
) -> Callable[[], Fetched]:
    def fetch() -> Fetched:
        values, failure, retry_after, errors = {}, None, 0, 0
        for key, series in SERIES.items():
            try:
                values[key] = parse_series(get(series_url(series, today())))
                errors = 0
            except SourceError as exc:
                failure, retry_after, errors = exc.reason, exc.retry_after, errors + 1
                if exc.reason == "rate_limited" or errors == 2:  # fonte fora: não insistir
                    break
        return Fetched(values, failure, retry_after)

    return fetch


def stocks_fetcher(
    token: str | None, get: Get = http_get, clock: Callable[[], float] = time.monotonic
) -> Callable[[], Fetched]:
    """Um ativo por requisição (plano gratuito). Sem token, só os quatro de teste."""
    symbols = STOCKS if token else SANDBOX_STOCKS
    headers = {"Authorization": f"Bearer {token}"} if token else {}

    def fetch() -> Fetched:
        values: dict[str, Price] = {}
        failure, retry_after, errors = None, 0, 0
        deadline = clock() + STOCKS_DEADLINE_SECONDS
        for symbol in symbols:
            if clock() >= deadline:
                failure = "source_unavailable"
                break
            try:
                values.update(parse_brapi(get(BRAPI_URL + symbol, headers), (symbol,)))
                errors = 0
            except SourceError as exc:
                failure, retry_after, errors = exc.reason, exc.retry_after, errors + 1
                if exc.reason == "rate_limited" or errors == 2:
                    break
        return Fetched(values, failure, retry_after)

    return fetch
