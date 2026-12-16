"""Leitura de ZIP somente em memória. Nada é extraído para o disco.

Qualquer membro suspeito rejeita o arquivo inteiro. Os nomes dos membros podem conter CNPJ ou
chave de acesso, por isso não são devolvidos nem citados nas mensagens.
"""

import hashlib
import io
import stat
import zipfile
import zlib
from collections.abc import Collection
from dataclasses import dataclass

from app.core.errors import AppError
from app.core.uploads import UploadedFile

_CENTRAL_DIRECTORY_SIGNATURE = b"PK\x01\x02"
_RATIO_FLOOR = 100 * 1024  # abaixo disso, razão alta não representa risco


@dataclass(frozen=True)
class ZipLimits:
    max_members: int = 100
    max_member_bytes: int = 2 * 1024 * 1024
    max_total_bytes: int = 20 * 1024 * 1024
    max_ratio: int = 100


def _reject(code: str, message: str, status: int = 422) -> AppError:
    return AppError(status, code, message)


def _too_many() -> AppError:
    return _reject("zip_too_many_members", "ZIP com arquivos demais.", 413)


def _is_unsafe_name(name: str) -> bool:
    parts = name.split("/")
    return (
        not name
        or name.startswith("/")
        or "\\" in name
        or ":" in name
        or ".." in parts
        or any(ord(char) < 32 for char in name)
    )


def _check_member(info: zipfile.ZipInfo, extensions: Collection[str], limits: ZipLimits) -> None:
    # orig_filename: o zipfile normaliza `filename` (barras no Windows, corte no byte nulo).
    if _is_unsafe_name(info.orig_filename):
        raise _reject("zip_unsafe_name", "ZIP com nome de arquivo não permitido.")
    if stat.S_ISLNK(info.external_attr >> 16):
        raise _reject("zip_unsafe_name", "ZIP com link simbólico.")
    if info.flag_bits & 0x1:
        raise _reject("zip_encrypted", "ZIP protegido por senha não é aceito.")
    if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise _reject("zip_unsupported_compression", "Método de compressão não suportado.", 415)
    if info.is_dir():
        return
    if not info.filename.lower().endswith(tuple(extensions)):
        raise _reject("zip_unsupported_member", "ZIP com tipo de arquivo não suportado.", 415)
    if info.file_size > limits.max_member_bytes:
        raise _reject("zip_member_too_large", "Arquivo interno do ZIP acima do limite.", 413)
    if info.file_size > max(_RATIO_FLOOR, info.compress_size * limits.max_ratio):
        raise _reject("zip_suspicious_ratio", "Razão de compressão suspeita.")


def read_zip(
    data: bytes, *, allowed_extensions: Collection[str], limits: ZipLimits = ZipLimits()
) -> list[UploadedFile]:
    # Conta antes de abrir: o zipfile carrega o diretório central inteiro na memória.
    # A folga de um membro cobre diretórios e coincidências nos bytes comprimidos.
    if data.count(_CENTRAL_DIRECTORY_SIGNATURE) > limits.max_members * 2:
        raise _too_many()
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
            if len(infos) > limits.max_members:
                raise _too_many()
            for info in infos:
                _check_member(info, allowed_extensions, limits)
            if len({info.filename for info in infos}) != len(infos):
                raise _reject("zip_duplicated_name", "ZIP com nomes de arquivo repetidos.")

            files = [info for info in infos if not info.is_dir()]
            if not files:
                raise _reject("zip_empty", "ZIP sem arquivos.")
            total = sum(info.file_size for info in files)
            if total > limits.max_total_bytes:
                raise _reject("zip_too_large", "Conteúdo descompactado acima do limite.", 413)
            if total > max(_RATIO_FLOOR, len(data) * limits.max_ratio):
                raise _reject("zip_suspicious_ratio", "Razão de compressão suspeita.")

            members = []
            for info in files:
                # O zipfile não lê além de file_size e confere o CRC.
                content = archive.read(info)
                extension = next(
                    ext for ext in allowed_extensions if info.filename.lower().endswith(ext)
                )
                digest = hashlib.sha256(content).hexdigest()
                members.append(UploadedFile(extension, digest, content))
            return members
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, UnicodeDecodeError):
        raise _reject("zip_invalid", "ZIP inválido ou corrompido.") from None
