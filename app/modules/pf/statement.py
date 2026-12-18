"""Leitura de faturas e extratos (CSV, OFX e PDF) para um formato único de lançamento.

Sinal normalizado: compra positiva; estorno e pagamento negativos.
"""

import json
import re
import subprocess
import sys
import threading
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Literal

from app.modules.reconciliation.csv_parser import CsvError, parse_csv
from app.modules.reconciliation.ofx_parser import OfxError, parse_ofx

PDF_TIMEOUT_SECONDS = 15
_PDF_SLOT = threading.BoundedSemaphore(1)  # um PDF por vez: a memória é curta
_WORKER = Path(__file__).with_name("pdf_worker.py")

PurchaseSign = Literal["positive", "negative"]
SourceKind = Literal["csv", "ofx", "pdf"]

# Nomes de coluna comuns em exportações de cartão, além dos já aceitos pelo leitor de CSV.
_CSV_ALIASES = {
    "date": {"data da compra", "data compra"},
    "amount": {"valor em r", "amount brl"},
    "description": {"title", "estabelecimento", "lancamento", "detalhes"},
}
PAYMENT = re.compile(r"\b(PAGAMENTO|PAGTO|PGTO)\b", re.IGNORECASE)

_MONTHS = "JAN FEV MAR ABR MAI JUN JUL AGO SET OUT NOV DEZ".split()
_DATE = rf"\d{{2}}/\d{{2}}(?:/\d{{4}}|/\d{{2}})?|\d{{1,2}}\s+(?:{'|'.join(_MONTHS)})\b"
_STARTS_WITH_DATE = re.compile(rf"\s*(?:{_DATE})", re.IGNORECASE)
_PDF_LINE = re.compile(
    rf"\s*(?P<date>{_DATE})\s+(?P<description>.+?)\s+"
    r"(?P<amount>-?\s*(?:R\$\s*)?-?\d{1,3}(?:\.\d{3})*,\d{2}-?)\s*",
    re.IGNORECASE,
)
# Faturas como a do Nubank escrevem o negativo com o sinal tipográfico, não com o hífen.
_MINUS = str.maketrans("\u2212\u2013", "--")
# Cabeçalho da lista de lançamentos; o que vem antes é resumo, simulação e limites.
_SECTION = re.compile(
    rf"^\s*TRANSA[ÇC][ÕO]ES\b|\bTRANSA[ÇC][ÕO]ES\s+DE\s+\d{{1,2}}\s+(?:{'|'.join(_MONTHS)})\b"
)
_SECTION_DATE = re.compile(rf"\s*\d{{1,2}}\s+(?:{'|'.join(_MONTHS)})\b", re.IGNORECASE)
# Quitação da fatura anterior: não é gasto nem estorno desta.
_BILL_PAYMENT = re.compile(r"\bPAGAMENTO\s+(?:EM\s+\d{1,2}\s+[A-Z]{3}|RECEBIDO)\b", re.IGNORECASE)
_CARD_DIGITS = re.compile(r"^[•·*.]{2,}\s*\d{4}\s+")


class StatementError(Exception):
    """Erro que impede a leitura. Nunca carrega conteúdo do arquivo."""

    def __init__(self, code: str, fields: Sequence[str] = ()) -> None:
        super().__init__(code)
        self.code = code
        self.fields = tuple(fields)


@dataclass(frozen=True)
class RawEntry:
    position: int  # linha do CSV ou do PDF, ou ordem no OFX
    date: date
    amount: Decimal  # já normalizado: compra positiva
    description: str = field(repr=False)
    bank_id: str | None = field(default=None, repr=False)  # FITID


@dataclass(frozen=True)
class Parsed:
    entries: tuple[RawEntry, ...]
    issues: tuple[tuple[int, str], ...]  # (posição, código)


def _purchase_sign(entries: Sequence[tuple[Decimal, str]], chosen: PurchaseSign | None) -> int:
    """Sem escolha explícita, só decide quando o próprio arquivo mostra o sinal."""
    if chosen:
        return 1 if chosen == "positive" else -1
    signs = {1 if amount > 0 else -1 for amount, _ in entries if amount}
    if len(signs) <= 1:
        return signs.pop() if signs else 1
    paid = {1 if a > 0 else -1 for a, text in entries if a and PAYMENT.search(text)}
    if len(paid) == 1:
        return -paid.pop()
    raise StatementError("purchase_sign_required", ["purchase_sign"])


def read_csv(data: bytes, options: dict, purchase_sign: PurchaseSign | None) -> Parsed:
    try:
        result = parse_csv(data, extra_aliases=_CSV_ALIASES, **options)
    except CsvError as exc:
        raise StatementError(exc.code, exc.fields) from None
    if any(row.description is None for row in result.rows):
        if all(row.description is None for row in result.rows):
            raise StatementError("mapping_required", ["description"])
    sign = _purchase_sign([(r.amount, r.description or "") for r in result.rows], purchase_sign)
    entries = tuple(
        RawEntry(row.line, row.date, row.amount * sign, row.description or "")
        for row in result.rows
    )
    return Parsed(entries, tuple((issue.line, issue.code) for issue in result.issues))


def read_ofx(data: bytes, purchase_sign: PurchaseSign | None) -> Parsed:
    try:
        result = parse_ofx(data)
    except OfxError as exc:
        raise StatementError(exc.code) from None
    if any(t.currency not in (None, "BRL") for t in result.transactions):
        raise StatementError("unsupported_currency")
    sign = 1 if purchase_sign == "positive" else -1  # no padrão OFX, débito é negativo
    entries = tuple(
        RawEntry(
            t.position,
            t.date,
            t.amount * sign,
            " ".join(dict.fromkeys(part for part in (t.name, t.memo) if part)),
            t.fit_id,
        )
        for t in result.transactions
    )
    return Parsed(entries, tuple((i.transaction, i.code) for i in result.issues))


def extract_pdf_pages(data: bytes) -> list[str]:
    if not _PDF_SLOT.acquire(timeout=PDF_TIMEOUT_SECONDS):
        raise StatementError("pdf_busy")
    try:
        done = subprocess.run(
            [sys.executable, "-I", str(_WORKER)],
            input=data,
            capture_output=True,
            timeout=PDF_TIMEOUT_SECONDS,
            check=True,
        )
        result = json.loads(done.stdout)
    except subprocess.TimeoutExpired:
        raise StatementError("pdf_timeout") from None
    except (subprocess.CalledProcessError, ValueError):
        raise StatementError("pdf_too_complex") from None
    finally:
        _PDF_SLOT.release()
    if "error" in result:
        raise StatementError(result["error"])
    return result["pages"]


def _pdf_date(value: str, statement_date: date | None) -> date | None:
    parts = value.upper().replace("/", " ").split()
    month = _MONTHS.index(parts[1]) + 1 if parts[1] in _MONTHS else int(parts[1])
    try:
        if len(parts) == 3:
            year = int(parts[2])
            return date(year + 2000 if year < 100 else year, month, int(parts[0]))
        if statement_date is None:
            raise StatementError("statement_date_required", ["statement_date"])
        # Mês depois do fechamento é do ano anterior (dezembro numa fatura de janeiro).
        year = statement_date.year - (month > statement_date.month)
        return date(year, month, int(parts[0]))
    except ValueError:
        return None


def parse_pdf_lines(
    pages: Sequence[str], statement_date: date | None, purchase_sign: PurchaseSign | None
) -> Parsed:
    """Reconhece linhas `data  descrição  valor`. O que começa com data e não casa é apontado.

    Se houver o cabeçalho `TRANSAÇÕES`, só valem as linhas depois dele que começam com `DD MMM`,
    e o pagamento da fatura anterior é ignorado.
    """
    if not any(page.strip() for page in pages):
        raise StatementError("pdf_without_text")
    sign = -1 if purchase_sign == "negative" else 1
    entries, issues = [], []
    lines = [
        unicodedata.normalize("NFC", line).translate(_MINUS)
        for page in pages
        for line in page.splitlines()
    ]
    header = next((n for n, line in enumerate(lines, start=1) if _SECTION.search(line)), None)
    starts = _SECTION_DATE if header else _STARTS_WITH_DATE
    for number, line in enumerate(lines, start=1):
        if header and (number <= header or not _SECTION_DATE.match(line)):
            continue
        match = _PDF_LINE.fullmatch(line)
        if not match:
            if starts.match(line):
                issues.append((number, "unrecognized_line"))
            continue
        when = _pdf_date(match["date"], statement_date)
        if when is None:
            issues.append((number, "invalid_date"))
            continue
        raw = re.sub(r"R\$|\s", "", match["amount"], flags=re.IGNORECASE)
        amount = Decimal(raw.strip("-").replace(".", "").replace(",", "."))
        if "-" in raw:
            amount = -amount
        description = " ".join(match["description"].split())
        if header:
            if _BILL_PAYMENT.search(description):
                continue
            description = _CARD_DIGITS.sub("", description)
        entries.append(RawEntry(number, when, amount * sign, description))
    return Parsed(tuple(entries), tuple(issues))
