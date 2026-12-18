"""Cotações de demonstração via brapi, com cache em memória. Isolado dos módulos contábeis.

A rota não recebe tickers: só os quatro que a brapi libera sem token são consultados.
"""

import json
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Literal
from urllib.error import HTTPError
from urllib.request import Request, urlopen

TICKERS = ("PETR4", "MGLU3", "VALE3", "ITUB4")
SOURCE_URL = "https://brapi.dev/api/v2/stocks/quote?symbols=" + ",".join(TICKERS)
CACHE_SECONDS = 4 * 60 * 60
MAX_STALE_SECONDS = 24 * 60 * 60  # depois disso o valor antigo não é mais exibido
RETRY_SECONDS = 5 * 60  # após falha, evita insistir na fonte
TIMEOUT_SECONDS = 3  # por operação de rede
MAX_RESPONSE_BYTES = 64 * 1024

Status = Literal["delayed", "stale", "unavailable"]
Reason = Literal["rate_limited", "source_unavailable", "invalid_response"]

logger = logging.getLogger("melofin")


class SourceError(Exception):
    def __init__(self, reason: Reason, retry_after: int = 0) -> None:
        super().__init__(reason)
        self.reason = reason
        self.retry_after = retry_after


@dataclass(frozen=True)
class Price:
    price: Decimal
    change_percent: Decimal | None
    market_time: datetime | None


@dataclass(frozen=True)
class Quote:
    symbol: str
    status: Status
    price: Decimal | None = None
    change_percent: Decimal | None = None
    market_time: datetime | None = None
    age_seconds: int | None = None  # desde a consulta à fonte


@dataclass(frozen=True)
class Snapshot:
    quotes: tuple[Quote, ...]
    failure: Reason | None  # motivo da última tentativa malsucedida


def fetch_brapi() -> bytes:
    request = Request(SOURCE_URL, headers={"User-Agent": "melofin-api"})
    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            data = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as exc:
        if exc.code != 429:
            raise SourceError("source_unavailable") from None
        wait = str(exc.headers.get("Retry-After", ""))
        raise SourceError("rate_limited", int(wait) if wait.isdigit() else 0) from None
    except Exception:  # rede, DNS, TLS, timeout ou resposta truncada
        raise SourceError("source_unavailable") from None
    if len(data) > MAX_RESPONSE_BYTES:
        raise SourceError("invalid_response")
    return data


def _decimal(value: object) -> Decimal | None:
    return value if isinstance(value, Decimal) and value.is_finite() else None


def _time(value: object) -> datetime | None:
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def parse_brapi(data: bytes, allowed: tuple[str, ...] = TICKERS) -> dict[str, Price]:
    """Itens incompletos ou em outra moeda são ignorados; sem nenhum, a resposta é inválida."""
    try:
        results = json.loads(data, parse_float=Decimal, parse_int=Decimal)["results"]
        entries = [(item["symbol"], item["data"]) for item in results]
        prices = {}
        for symbol, fields in entries:
            price = _decimal(fields.get("regularMarketPrice"))
            if symbol in allowed and fields.get("currency") == "BRL" and price and price > 0:
                prices[symbol] = Price(
                    price,
                    _decimal(fields.get("regularMarketChangePercent")),
                    _time(fields.get("regularMarketTime")),
                )
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise SourceError("invalid_response") from None
    if not prices:
        raise SourceError("invalid_response")
    return prices


class QuoteService:
    def __init__(
        self,
        fetch: Callable[[], bytes] = fetch_brapi,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._fetch = fetch
        self._clock = clock
        self._lock = threading.Lock()  # uma única consulta à fonte por vez
        self._cache: dict[str, tuple[Price, float]] = {}
        self._next_attempt: float | None = None
        self._failure: Reason | None = None

    def _refresh(self) -> None:
        try:
            prices = parse_brapi(self._fetch())
        except SourceError as exc:
            logger.warning("quotes source failed: %s", exc.reason)
            self._failure = exc.reason
            wait = min(max(exc.retry_after, RETRY_SECONDS), CACHE_SECONDS)
        else:
            now = self._clock()
            self._cache.update((symbol, (price, now)) for symbol, price in prices.items())
            complete = len(prices) == len(TICKERS)
            self._failure = None if complete else "invalid_response"
            wait = CACHE_SECONDS if complete else RETRY_SECONDS
        self._next_attempt = self._clock() + wait

    def _quote(self, symbol: str, now: float) -> Quote:
        if symbol in self._cache:
            price, fetched = self._cache[symbol]
            age = now - fetched
            if age < MAX_STALE_SECONDS:
                return Quote(
                    symbol,
                    "delayed" if age < CACHE_SECONDS else "stale",
                    price.price,
                    price.change_percent,
                    price.market_time,
                    int(age),
                )
        return Quote(symbol, "unavailable")

    def snapshot(self) -> Snapshot:
        with self._lock:
            if self._next_attempt is None or self._clock() >= self._next_attempt:
                self._refresh()
            now = self._clock()
            return Snapshot(tuple(self._quote(s, now) for s in TICKERS), self._failure)
