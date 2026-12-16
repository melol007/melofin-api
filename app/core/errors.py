"""Contrato uniforme de erro. Nenhuma resposta ou log carrega conteúdo enviado pelo usuário."""

import logging
import os
import traceback
from collections.abc import Mapping, Sequence

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger("melofin.errors")


class ErrorDetail(BaseModel):
    field: str | None = None
    code: str


class ErrorBody(BaseModel):
    code: str
    message: str
    details: list[ErrorDetail] = []


class ErrorResponse(BaseModel):
    error: ErrorBody


class AppError(Exception):
    """Erro esperado. `message` e `details` são públicos: nunca inclua dados do arquivo."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: Sequence[ErrorDetail] = (),
    ) -> None:
        super().__init__(code)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = list(details)


_HTTP_ERRORS = {
    400: ("bad_request", "Requisição inválida."),
    404: ("not_found", "Recurso não encontrado."),
    405: ("method_not_allowed", "Método não permitido."),
    413: ("payload_too_large", "Conteúdo maior que o limite."),
    415: ("unsupported_media_type", "Tipo de conteúdo não suportado."),
    429: ("rate_limited", "Muitas requisições. Tente novamente mais tarde."),
}


def error_response(
    status_code: int,
    code: str,
    message: str,
    details: Sequence[ErrorDetail] = (),
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    body = ErrorResponse(error=ErrorBody(code=code, message=message, details=list(details)))
    return JSONResponse(body.model_dump(), status_code=status_code, headers=headers)


async def _handle_app_error(request: Request, exc: AppError) -> JSONResponse:
    return error_response(exc.status_code, exc.code, exc.message, exc.details)


async def _handle_http_error(request: Request, exc: HTTPException) -> JSONResponse:
    code, message = _HTTP_ERRORS.get(exc.status_code, ("http_error", "Falha na requisição."))
    return error_response(exc.status_code, code, message, headers=exc.headers)


async def _handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    # `input`, `ctx` e `msg` ficam de fora: podem repetir o valor enviado.
    details = [
        ErrorDetail(field=".".join(str(part) for part in error["loc"]), code=error["type"])
        for error in exc.errors()
    ]
    return error_response(422, "validation_error", "Parâmetros inválidos.", details)


class UnhandledErrorMiddleware:
    """Converte falhas inesperadas em 500 sem registrar a mensagem da exceção."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started = False

        async def tracked_send(message: Message) -> None:
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self.app(scope, receive, tracked_send)
        except Exception as exc:
            frame = traceback.extract_tb(exc.__traceback__)[-1]
            logger.error(
                "unhandled_exception type=%s at=%s:%s",
                type(exc).__name__,
                os.path.basename(frame.filename),
                frame.lineno,
            )
            if started:
                raise RuntimeError("falha após o início da resposta") from None
            response = error_response(500, "internal_error", "Erro interno.")
            await response(scope, receive, send)


def register_error_handlers(app: FastAPI) -> None:
    """Chame antes de adicionar o CORS, para que o 500 também leve os cabeçalhos CORS."""
    app.add_exception_handler(AppError, _handle_app_error)
    app.add_exception_handler(HTTPException, _handle_http_error)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
    app.add_middleware(UnhandledErrorMiddleware)
