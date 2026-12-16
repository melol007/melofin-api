"""Leitura de extratos OFX/QFX (SGML 1.x e XML 2.x).

Usa o `ofxtools` só para montar a árvore de elementos. A conversão estrita para os modelos
dele não é usada: os campos necessários são lidos e validados aqui. Número de conta e agência
não são extraídos. Erros não carregam conteúdo do arquivo.
"""

import html
import io
import logging
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal

from ofxtools.header import OFXHeaderV1, OFXHeaderV2, parse_header
from ofxtools.Parser import TreeBuilder

MAX_TRANSACTIONS = 20_000
MAX_HEADER_BYTES = 2048

# O ofxtools registra valores do arquivo em nível DEBUG.
logging.getLogger("ofxtools").setLevel(logging.WARNING)

# Campo de texto vazio e sem fechamento (comum em SGML) engoliria os campos seguintes.
_EMPTY_LEAF = re.compile(r"<(MEMO|NAME|CHECKNUM|REFNUM|FITID)>(?=\s*<(?!/\1>))")
_AMOUNT = re.compile(r"[+-]?[0-9]{1,15}([.,][0-9]{1,2})?")
_DATE = re.compile(r"([0-9]{4})([0-9]{2})([0-9]{2})([0-9]{6}(\.[0-9]+)?)?(\s*\[[^\]]*\])?")


class OfxError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class OfxIssue:
    transaction: int  # posição no arquivo, a partir de 1
    code: Literal["invalid_date", "invalid_amount", "missing_fitid", "duplicated_fitid"]


@dataclass(frozen=True)
class OfxTransaction:
    position: int
    statement: int  # distingue contas sem guardar o número delas
    date: date  # data informada pelo banco, sem conversão de fuso
    amount: Decimal
    currency: str | None
    kind: str | None
    fit_id: str | None = field(default=None, repr=False)
    check_number: str | None = field(default=None, repr=False)
    name: str | None = field(default=None, repr=False)
    memo: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class OfxResult:
    statements: int
    transactions: tuple[OfxTransaction, ...]
    issues: tuple[OfxIssue, ...]


class _StrictTreeBuilder(TreeBuilder):
    """O construtor do Python não confere os fechamentos e montaria uma árvore errada calada."""

    def __init__(self) -> None:
        super().__init__()
        self._open_tags: list[str] = []

    def start(self, tag, attrs):
        self._open_tags.append(tag)
        return super().start(tag, attrs)

    def end(self, tag):
        if not self._open_tags or self._open_tags.pop() != tag:
            raise OfxError("malformed_ofx")
        return super().end(tag)

    def close(self):
        if self._open_tags:
            raise OfxError("malformed_ofx")
        return super().close()


def _check_envelope(data: bytes) -> None:
    upper = data.upper()
    if b"<!DOCTYPE" in upper or b"<!ENTITY" in upper:
        raise OfxError("dtd_forbidden")
    # CDATA sem fechamento leva a expressão regular do ofxtools a tempo quadrático.
    if b"<![CDATA[" in upper:
        raise OfxError("unsupported_cdata")

    # O ofxtools procura o cabeçalho no arquivo inteiro; um cabeçalho inválido com muitos
    # espaços trava a busca. Por isso ele é conferido antes, num trecho curto.
    start = data.find(b"<OFX>")
    if not 0 <= start <= MAX_HEADER_BYTES:
        raise OfxError("invalid_header")
    head = data[:start].removeprefix(b"\xef\xbb\xbf").decode("ascii", "replace")
    if head.lstrip().startswith("<?xml"):
        found = OFXHeaderV2.regex.search(head)
    else:
        found = OFXHeaderV1.regex.match(head)
    if not found:
        raise OfxError("invalid_header")


def _load(data: bytes) -> ET.Element:
    _check_envelope(data)
    try:
        _, message = parse_header(io.BytesIO(data))
    except UnicodeDecodeError:
        raise OfxError("invalid_encoding") from None
    except Exception:  # as mensagens do ofxtools repetem o cabeçalho
        raise OfxError("invalid_header") from None

    try:
        builder = _StrictTreeBuilder()
        builder.feed(_EMPTY_LEAF.sub("", message))
        root = builder.close()
    except Exception:  # ParseError, IndexError ou AssertionError, todos com conteúdo
        raise OfxError("malformed_ofx") from None
    if root is None or root.tag != "OFX":
        raise OfxError("malformed_ofx")
    return root


def _text(parent: ET.Element, path: str) -> str | None:
    value = (parent.findtext(path) or "").strip()
    return html.unescape(value) or None


def _parse_date(value: str | None) -> date | None:
    match = _DATE.fullmatch(value or "")
    if not match:
        return None
    try:
        return date(int(match[1]), int(match[2]), int(match[3]))
    except ValueError:
        return None


def parse_ofx(data: bytes) -> OfxResult:
    root = _load(data)
    statements = [node for node in root.iter() if node.tag in ("STMTRS", "CCSTMTRS")]
    if not statements:
        raise OfxError("no_statement")

    transactions: list[OfxTransaction] = []
    issues: list[OfxIssue] = []
    seen_ids: set[tuple[int, str]] = set()
    position = 0

    for index, statement in enumerate(statements):
        currency = _text(statement, "CURDEF")
        for node in statement.iter("STMTTRN"):
            position += 1
            if position > MAX_TRANSACTIONS:
                raise OfxError("too_many_transactions")

            posted = _parse_date(_text(node, "DTPOSTED"))
            raw_amount = _text(node, "TRNAMT") or ""
            amount = None
            if _AMOUNT.fullmatch(raw_amount):
                amount = Decimal(raw_amount.replace(",", "."))
            if posted is None:
                issues.append(OfxIssue(position, "invalid_date"))
            if amount is None:
                issues.append(OfxIssue(position, "invalid_amount"))
            if posted is None or amount is None:
                continue

            fit_id = _text(node, "FITID")
            if fit_id is None:
                issues.append(OfxIssue(position, "missing_fitid"))
            elif (index, fit_id) in seen_ids:
                issues.append(OfxIssue(position, "duplicated_fitid"))
            else:
                seen_ids.add((index, fit_id))

            transactions.append(
                OfxTransaction(
                    position=position,
                    statement=index,
                    date=posted,
                    amount=amount,
                    currency=currency,
                    kind=_text(node, "TRNTYPE"),
                    fit_id=fit_id,
                    check_number=_text(node, "CHECKNUM"),
                    name=_text(node, "NAME") or _text(node, "PAYEE/NAME"),
                    memo=_text(node, "MEMO"),
                )
            )

    return OfxResult(len(statements), tuple(transactions), tuple(issues))
