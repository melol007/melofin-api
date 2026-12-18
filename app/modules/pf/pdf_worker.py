"""Extrai o texto de um PDF em um processo separado: PDF no stdin, JSON no stdout.

Roda como script (não importa a aplicação) para poder ser encerrado por tempo e para a memória
voltar ao sistema ao terminar. Nada é gravado em disco e nenhum erro carrega conteúdo.
"""

import io
import json
import logging
import sys

MAX_PAGES = 30
MAX_CHARS = 300_000
MEMORY_LIMIT = 300 * 1024 * 1024


def _limit_memory() -> None:
    try:
        import resource  # não existe no Windows
    except ImportError:
        return
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT, MEMORY_LIMIT))


def extract(data: bytes) -> dict:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        return {"error": "pdf_encrypted"}
    if len(reader.pages) > MAX_PAGES:
        return {"error": "pdf_too_many_pages"}
    pages, size = [], 0
    for page in reader.pages:
        text = page.extract_text(extraction_mode="layout") or ""
        size += len(text)
        if size > MAX_CHARS:
            return {"error": "pdf_too_complex"}
        pages.append(text)
    return {"pages": pages}


def main() -> None:
    logging.disable(logging.CRITICAL)  # avisos do pypdf podem citar o arquivo
    _limit_memory()
    try:
        result = extract(sys.stdin.buffer.read())
    except MemoryError:
        result = {"error": "pdf_too_complex"}
    except Exception:
        result = {"error": "pdf_invalid"}
    sys.stdout.write(json.dumps(result))  # ASCII: independe da codificação do console


if __name__ == "__main__":
    main()
