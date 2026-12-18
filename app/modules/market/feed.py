"""Cache em memória comum às fontes de mercado, com TTL, valor antigo marcado e recuo.

Três tempos distintos: a data ou hora de referência (dada pela fonte), a hora da consulta
(`fetched_at`) e a idade do valor guardado. Nada aqui é tempo real.
"""

import logging
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app.modules.market.quotes import SourceError

TIMEOUT_SECONDS = 3  # por operação de rede
MAX_RESPONSE_BYTES = 64 * 1024
RETRY_SECONDS = 5 * 60  # após falha, evita insistir na fonte
ATTEMPTS = 2  # uma repetição, só para falha de rede ou erro do servidor

logger = logging.getLogger("melofin")


def http_get(url: str, headers: Mapping[str, str] | None = None) -> bytes:
    request = Request(url, headers={"User-Agent": "melofin-api", **(headers or {})})
    for attempt in range(1, ATTEMPTS + 1):
        try:
            with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                data = response.read(MAX_RESPONSE_BYTES + 1)
            break
        except HTTPError as exc:
            if exc.code == 429:
                wait = str(exc.headers.get("Retry-After", ""))
                raise SourceError("rate_limited", int(wait) if wait.isdigit() else 0) from None
            if exc.code < 500 or attempt == ATTEMPTS:
                raise SourceError("source_unavailable") from None
        except Exception:  # rede, DNS, TLS, timeout ou resposta truncada
            if attempt == ATTEMPTS:
                raise SourceError("source_unavailable") from None
    if len(data) > MAX_RESPONSE_BYTES:
        raise SourceError("invalid_response")
    return data


@dataclass(frozen=True)
class Item:
    key: str
    value: Any  # None quando indisponível
    stale: bool = False
    fetched_at: datetime | None = None
    age_seconds: int | None = None


@dataclass(frozen=True)
class Fetched:
    values: Mapping[str, Any]
    failure: str | None = None  # quando só parte veio
    retry_after: int = 0


class Feed:
    def __init__(
        self,
        keys: Sequence[str],
        fetch: Callable[[], Fetched],
        *,
        ttl: int,
        max_stale: int,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.keys = tuple(keys)
        self.ttl = ttl
        self._fetch, self._max_stale = fetch, max_stale
        self._clock, self._now = clock, now
        self._lock = threading.Lock()  # uma única consulta à fonte por vez
        self._cache: dict[str, tuple[Any, float, datetime]] = {}
        self._next_attempt: float | None = None
        self._failure: str | None = None

    def _refresh(self) -> None:
        try:
            fetched = self._fetch()
        except SourceError as exc:
            fetched = Fetched({}, exc.reason, exc.retry_after)
        moment, stamp = self._clock(), self._now()
        for key, value in fetched.values.items():
            self._cache[key] = (value, moment, stamp)
        self._failure = fetched.failure
        if self._failure is None and set(self.keys) - set(fetched.values):
            self._failure = "invalid_response"
        if self._failure:
            logger.warning("market source failed: %s", self._failure)
            wait = min(max(fetched.retry_after, RETRY_SECONDS), self.ttl)
        else:
            wait = self.ttl
        self._next_attempt = moment + wait

    def _item(self, key: str, moment: float) -> Item:
        if key in self._cache:
            value, at, stamp = self._cache[key]
            age = moment - at
            if age < self._max_stale:
                return Item(key, value, age >= self.ttl, stamp, int(age))
        return Item(key, None)

    def snapshot(self) -> tuple[list[Item], str | None]:
        with self._lock:
            if self._next_attempt is None or self._clock() >= self._next_attempt:
                self._refresh()
            moment = self._clock()
            return [self._item(key, moment) for key in self.keys], self._failure
