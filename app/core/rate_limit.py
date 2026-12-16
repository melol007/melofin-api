"""Limite de requisições de envio (POST), em memória e por processo.

Duas camadas: por cliente e global. O IP do cliente vem de X-Forwarded-For, que pode ser
falsificado; por isso o limite global, que não depende de cabeçalho, é a proteção que vale.
Os contadores zeram quando o processo reinicia. O IP não é registrado em log.
"""

import math
import time
from collections import deque
from collections.abc import Callable

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.errors import error_response

WINDOW_SECONDS = 60
PER_CLIENT_LIMIT = 30
GLOBAL_LIMIT = 120


def _client_key(scope: Scope) -> str:
    forwarded = Headers(scope=scope).get("x-forwarded-for", "").split(",")[0].strip()
    if forwarded:
        return forwarded[:64]
    client = scope.get("client")
    return client[0] if client else "unknown"


class RateLimitMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        per_client: int = PER_CLIENT_LIMIT,
        total: int = GLOBAL_LIMIT,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.app = app
        self.per_client = per_client
        self.total = total
        self.clock = clock
        # Só requisições aceitas são guardadas, então há no máximo `total` entradas.
        self.accepted: deque[tuple[float, str]] = deque()

    def _retry_after(self, key: str) -> int | None:
        """Registra a requisição e devolve None, ou os segundos até haver vaga."""
        now = self.clock()
        while self.accepted and now - self.accepted[0][0] >= WINDOW_SECONDS:
            self.accepted.popleft()

        own = [moment for moment, owner in self.accepted if owner == key]
        if len(own) >= self.per_client:
            oldest = own[0]
        elif len(self.accepted) >= self.total:
            oldest = self.accepted[0][0]
        else:
            self.accepted.append((now, key))
            return None
        return max(1, math.ceil(oldest + WINDOW_SECONDS - now))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # GET não processa arquivos; o health check e o preflight não podem ser barrados.
        if scope["type"] != "http" or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return

        wait = self._retry_after(_client_key(scope))
        if wait is None:
            await self.app(scope, receive, send)
            return
        response = error_response(
            429,
            "rate_limited",
            "Muitas requisições. Tente novamente mais tarde.",
            headers={"Retry-After": str(wait), "Cache-Control": "no-store"},
        )
        await response(scope, receive, send)
