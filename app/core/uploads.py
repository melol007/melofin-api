"""Limites de requisição e leitura de uploads somente em memória."""

import hashlib
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field

from fastapi import UploadFile
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.formparsers import MultiPartParser
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import Settings
from app.core.errors import AppError, error_response

_BODY_METHODS = {"POST", "PUT", "PATCH"}
_TOO_LARGE = "Conteúdo maior que o limite."


class UploadGuardMiddleware:
    """Limita o corpo antes do parsing e marca as respostas como não armazenáveis."""

    def __init__(self, app: ASGIApp, max_request_bytes: int) -> None:
        self.app = app
        self.max_request_bytes = max_request_bytes
        # O Starlette grava em disco arquivos acima de 1 MB. Como o corpo inteiro nunca passa
        # de max_request_bytes, este limiar mantém tudo em memória (vale para o processo).
        MultiPartParser.spool_max_size = max_request_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in _BODY_METHODS:
            await self.app(scope, receive, send)
            return

        async def no_store_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Cache-Control"] = "no-store"
            await send(message)

        declared = Headers(scope=scope).get("content-length")
        if declared is not None and (
            not declared.isdecimal() or int(declared) > self.max_request_bytes
        ):
            response = error_response(413, "payload_too_large", _TOO_LARGE)
            await response(scope, receive, no_store_send)
            return

        received = 0

        async def limited_receive() -> Message:
            # Content-Length pode faltar (chunked), então os bytes também são contados.
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > self.max_request_bytes:
                raise HTTPException(413)
            return message

        await self.app(scope, limited_receive, no_store_send)


@dataclass(frozen=True)
class UploadedFile:
    """Sem o nome original, que pode conter CNPJ ou chave de acesso."""

    extension: str
    sha256: str
    data: bytes = field(repr=False)


def _content_matches(extension: str, data: bytes) -> bool:
    if extension == ".zip":
        return data.startswith(b"PK\x03\x04")
    if extension == ".pdf":  # binário: tem bytes nulos
        return data.startswith(b"%PDF-")
    if b"\x00" in data:
        return False
    if extension == ".xml":
        return data.removeprefix(b"\xef\xbb\xbf").lstrip().startswith(b"<")
    return True


async def read_upload(
    upload: UploadFile, *, allowed_extensions: Collection[str], max_bytes: int
) -> UploadedFile:
    name = (upload.filename or "").lower()
    extension = next((ext for ext in allowed_extensions if name.endswith(ext)), None)
    if extension is None:
        raise AppError(415, "unsupported_file_type", "Extensão de arquivo não suportada.")

    data = await upload.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise AppError(413, "file_too_large", "Arquivo maior que o limite.")
    if not data.strip():
        raise AppError(422, "empty_file", "Arquivo vazio.")
    if not _content_matches(extension, data):
        raise AppError(415, "content_mismatch", "Conteúdo incompatível com a extensão.")
    return UploadedFile(extension, hashlib.sha256(data).hexdigest(), data)


async def read_uploads(
    uploads: Sequence[UploadFile], *, allowed_extensions: Collection[str], settings: Settings
) -> list[UploadedFile]:
    if not uploads:
        raise AppError(422, "no_files", "Nenhum arquivo enviado.")
    if len(uploads) > settings.max_upload_files:
        raise AppError(413, "too_many_files", "Quantidade de arquivos acima do limite.")
    return [
        await read_upload(
            upload, allowed_extensions=allowed_extensions, max_bytes=settings.max_upload_bytes
        )
        for upload in uploads
    ]
