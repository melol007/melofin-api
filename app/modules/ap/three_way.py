"""Three-way match de contas a pagar: NF-e de compra, CSV de títulos e extrato OFX.

Qualquer uma das três fontes pode faltar (são necessárias duas). O que não puder ser conferido
sai como `not_checked` ou `unverified`, nunca como conferido. Nada é pago nem baixado.
"""

import re
import unicodedata
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Literal

from app.modules.fiscal.nfe_parser import NFeDocument
from app.modules.reconciliation.csv_parser import CsvRow
from app.modules.reconciliation.matching import DEFAULT_WINDOW_DAYS, reconcile
from app.modules.reconciliation.ofx_parser import OfxTransaction

Check = Literal["ok", "divergent", "unverified", "not_found", "not_checked"]
Settlement = Literal[
    "paid",
    "paid_off_date",
    "partial",
    "amount_divergence",
    "ambiguous",
    "not_found",
    "not_checked",
]

# Sufixos societários ignorados na comparação de nomes.
_NAME_NOISE = {"ltda", "sa", "s", "a", "me", "epp", "eireli"}


class ThreeWayError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class InvoiceResult:
    invoice: int  # posição na entrada, a partir de 1
    duplicate_of: int | None
    payable_lines: tuple[int, ...]
    supplier: Check
    document: Check
    amount: Check
    due_date: Check
    settlement: Settlement
    amount_difference: Decimal | None  # soma dos títulos menos vNF
    payments: tuple[int, ...]  # OfxTransaction.position


@dataclass(frozen=True)
class PayableResult:
    line: int
    settlement: Settlement
    payments: tuple[int, ...]


@dataclass(frozen=True)
class ThreeWayResult:
    invoices: tuple[InvoiceResult, ...]
    payables: tuple[PayableResult, ...]
    payables_without_invoice: tuple[int, ...]
    ambiguous_payables: tuple[int, ...]  # mais de uma nota possível
    duplicate_payables: tuple[tuple[int, ...], ...]
    unmatched_payments: tuple[int, ...]  # saídas do extrato sem título nem nota


def _digits(value: str | None) -> str:
    return "".join(re.findall(r"[0-9]", value or ""))


def _number(value: str | None) -> str | None:
    """Primeiro bloco de dígitos: em "NF 123/2" o número é 123 e 2 é a parcela."""
    found = re.search(r"[0-9]+", value or "")
    return (found.group().lstrip("0") or None) if found else None


def _name(value: str | None) -> str:
    plain = unicodedata.normalize("NFKD", value or "").encode("ascii", "ignore").decode()
    words = re.findall(r"[a-z0-9]+", plain.lower())
    return " ".join(w for w in words if w not in _NAME_NOISE)


def _supplier(invoice: NFeDocument, row: CsvRow) -> Check:
    declared, issuer = _digits(row.tax_id), _digits(invoice.issuer_id)
    if declared and issuer:
        return "ok" if declared == issuer else "divergent"
    ledger, emitter = _name(row.counterparty), _name(invoice.issuer_name)
    if not ledger or not emitter:
        return "unverified"
    # Nome diferente pode ser abreviação ou nome fantasia: não é divergência definitiva.
    return "ok" if ledger == emitter else "unverified"


def _duplicate_invoices(invoices: Sequence[NFeDocument]) -> dict[int, int]:
    seen: dict[tuple, int] = {}
    duplicates = {}
    for index, doc in enumerate(invoices, start=1):
        keys = []
        if doc.access_key:
            keys.append(("key", doc.access_key))
        if doc.issuer_id and doc.number:
            keys.append(("number", doc.issuer_id, doc.model, doc.series, doc.number))
        first = next((seen[k] for k in keys if k in seen), None)
        if first is not None:
            duplicates[index] = first
        for key in keys:
            seen.setdefault(key, index)
    return duplicates


def _link(
    invoices: dict[int, NFeDocument], payables: Sequence[CsvRow]
) -> tuple[dict[int, list[CsvRow]], list[int], list[int], set[int]]:
    by_number: dict[str, list[int]] = defaultdict(list)
    for index, doc in invoices.items():
        if number := _number(doc.number):
            by_number[number].append(index)

    linked: dict[int, list[CsvRow]] = defaultdict(list)
    without, ambiguous = [], []
    contested: set[int] = set()  # notas que disputam algum título
    for row in payables:
        candidates = by_number.get(_number(row.document) or "", [])
        if len(candidates) > 1:  # mesmo número de fornecedores diferentes
            candidates = [i for i in candidates if _supplier(invoices[i], row) == "ok"] or candidates
        if not candidates:
            without.append(row.line)
        elif len(candidates) > 1:
            ambiguous.append(row.line)
            contested.update(candidates)
        else:
            linked[candidates[0]].append(row)
    return linked, without, ambiguous, contested


def _duplicate_payables(rows: Sequence[CsvRow]) -> tuple[tuple[int, ...], ...]:
    groups: dict[tuple, list[int]] = defaultdict(list)
    for row in rows:
        if number := _number(row.document):
            supplier = _digits(row.tax_id) or _name(row.counterparty)
            groups[(number, supplier, abs(row.amount), row.due_date)].append(row.line)
    return tuple(sorted(tuple(sorted(g)) for g in groups.values() if len(g) > 1))


def _as_outflow(row: CsvRow) -> CsvRow:
    return replace(row, date=row.due_date or row.date, amount=-abs(row.amount))


def _from_invoices(invoices: dict[int, NFeDocument]) -> tuple[list[CsvRow], dict[int, int]]:
    """Sem CSV, as duplicatas da nota (ou o vNF) fazem o papel de títulos."""
    rows: list[CsvRow] = []
    owner: dict[int, int] = {}
    for index, doc in invoices.items():
        issued = doc.issued_at.date() if doc.issued_at else None
        parts = [(i.due_date or issued, i.amount) for i in doc.installments] or [
            (issued, doc.totals.invoice)
        ]
        for day, amount in parts:
            if day is None or not amount:
                continue
            owner[len(rows) + 1] = index
            rows.append(CsvRow(len(rows) + 1, day, -amount, document=doc.number))
    return rows, owner


def _settle(
    rows: list[CsvRow], bank: Sequence[OfxTransaction], window_days: int
) -> dict[int, tuple[Settlement, tuple[int, ...]]]:
    outflows = [t for t in bank if t.amount < 0]
    result = reconcile(outflows, rows, window_days=window_days)
    status: dict[Settlement | str, Settlement] = {
        "one_to_one": "paid",
        "grouped": "paid",
        "partial": "partial",
        "amount_divergence": "amount_divergence",
        "date_divergence": "paid_off_date",
    }
    settled: dict[int, tuple[Settlement, tuple[int, ...]]] = {
        row.line: ("not_found", ()) for row in rows
    }
    for item in result.ambiguous:
        if item.side == "ledger":
            settled[item.item] = ("ambiguous", ())
    for match in result.matches:
        for line in match.ledger:
            settled[line] = (status[match.kind], match.bank)
    return settled


def _combine(parts: list[Settlement]) -> Settlement:
    if not parts:
        return "not_checked"
    for status in ("ambiguous", "amount_divergence"):
        if status in parts:
            return status
    if all(p == "not_found" for p in parts):
        return "not_found"
    if "not_found" in parts or "partial" in parts:
        return "partial"
    return "paid_off_date" if "paid_off_date" in parts else "paid"


def _compare(
    doc: NFeDocument, rows: list[CsvRow]
) -> tuple[Check, Check, Check, Decimal | None]:
    """Fornecedor, valor, vencimento e diferença de uma nota com títulos."""
    suppliers = {_supplier(doc, row) for row in rows}
    supplier: Check = next(s for s in ("divergent", "unverified", "ok") if s in suppliers)

    amount: Check = "unverified"
    difference = None
    if doc.totals.invoice is not None:
        difference = sum((abs(r.amount) for r in rows), Decimal(0)) - doc.totals.invoice
        amount = "ok" if difference == 0 else "divergent"

    expected = sorted(i.due_date for i in doc.installments if i.due_date)
    declared = sorted(r.due_date for r in rows if r.due_date)
    due: Check = "not_checked"
    if expected and any(r.invalid_due_date for r in rows):
        due = "unverified"
    elif expected and declared:
        due = "ok" if expected == declared else "divergent"
    return supplier, amount, due, difference


def three_way_match(
    invoices: Sequence[NFeDocument] | None = None,
    payables: Sequence[CsvRow] | None = None,
    bank: Sequence[OfxTransaction] | None = None,
    *,
    window_days: int = DEFAULT_WINDOW_DAYS,
) -> ThreeWayResult:
    """`None` significa fonte não enviada; lista vazia, fonte enviada sem registros."""
    if sum(source is not None for source in (invoices, payables, bank)) < 2:
        raise ThreeWayError("at_least_two_sources_required")

    duplicates = _duplicate_invoices(invoices or ())
    unique = {
        i: doc for i, doc in enumerate(invoices or (), start=1) if i not in duplicates
    }
    linked, without, ambiguous, contested = _link(unique, payables or ())

    owner: dict[int, int] = {}
    if payables is None:
        rows, owner = _from_invoices(unique)
    else:
        rows = [_as_outflow(row) for row in payables]
    settled = _settle(rows, bank, window_days) if bank is not None else {}

    results = []
    for index, doc in enumerate(invoices or (), start=1):
        mine = linked.get(index, [])
        supplier: Check = "not_checked"
        document: Check = "not_checked"
        amount: Check = "not_checked"
        due: Check = "not_checked"
        difference = None
        lines: list[int] = []
        if index not in duplicates:
            lines = (
                [line for line, i in owner.items() if i == index]
                if payables is None
                else sorted(row.line for row in mine)
            )
            if payables is not None:
                missing: Check = "unverified" if index in contested else "not_found"
                document = "ok" if mine else missing
            if mine:
                supplier, amount, due, difference = _compare(doc, mine)
        results.append(
            InvoiceResult(
                invoice=index,
                duplicate_of=duplicates.get(index),
                payable_lines=tuple(lines) if payables is not None else (),
                supplier=supplier,
                document=document,
                amount=amount,
                due_date=due,
                settlement=_combine([settled[l][0] for l in lines if l in settled]),
                amount_difference=difference,
                payments=tuple(sorted({p for l in lines if l in settled for p in settled[l][1]})),
            )
        )

    used = {p for _, payments in settled.values() for p in payments}
    return ThreeWayResult(
        invoices=tuple(results),
        payables=tuple(
            PayableResult(row.line, *settled.get(row.line, ("not_checked", ())))
            for row in payables or ()
        ),
        payables_without_invoice=tuple(without) if invoices is not None else (),
        ambiguous_payables=tuple(ambiguous),
        duplicate_payables=_duplicate_payables(payables or ()),
        unmatched_payments=tuple(
            t.position for t in bank or () if t.amount < 0 and t.position not in used
        ),
    )
