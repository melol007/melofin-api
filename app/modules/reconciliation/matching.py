"""Sugestões determinísticas de conciliação entre extrato (OFX) e razão (CSV).

Nada é dado como conciliado: todo resultado é uma sugestão para revisão. Um par só é sugerido
quando é o único candidato dos dois lados; caso contrário é marcado como ambíguo.
Parciais e agrupamentos exigem o número do documento no texto do extrato.
"""

import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from app.modules.reconciliation.csv_parser import CsvRow
from app.modules.reconciliation.ofx_parser import OfxTransaction

DEFAULT_WINDOW_DAYS = 3
MAX_WINDOW_DAYS = 30
REFERENCE_WINDOW_DAYS = 90  # evita ligar números de documento repetidos em épocas distantes
MAX_CANDIDATE_PAIRS = 200_000  # muitos valores iguais tornariam a comparação quadrática
MIN_REFERENCE_DIGITS = 3

Kind = Literal["one_to_one", "grouped", "partial", "amount_divergence", "date_divergence"]
Basis = Literal["reference", "same_day", "date_window"]


class MatchingError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Match:
    kind: Kind
    basis: Basis
    bank: tuple[int, ...]  # OfxTransaction.position
    ledger: tuple[int, ...]  # CsvRow.line
    difference: Decimal  # razão menos extrato


@dataclass(frozen=True)
class Ambiguity:
    side: Literal["bank", "ledger"]
    item: int
    candidates: tuple[int, ...]


@dataclass(frozen=True)
class Reconciliation:
    matches: tuple[Match, ...]
    ambiguous: tuple[Ambiguity, ...]
    unmatched_bank: tuple[int, ...]
    unmatched_ledger: tuple[int, ...]
    duplicate_bank: tuple[tuple[int, ...], ...]
    duplicate_ledger: tuple[tuple[int, ...], ...]


def _reference(document: str | None) -> str | None:
    digits = "".join(re.findall(r"[0-9]", document or "")).lstrip("0")
    return digits if len(digits) >= MIN_REFERENCE_DIGITS else None


def _bank_references(item: OfxTransaction) -> set[str]:
    text = " ".join(filter(None, (item.name, item.memo, item.check_number)))
    return {run.lstrip("0") for run in re.findall(r"[0-9]+", text)}


def _duplicates(keys: dict[int, tuple]) -> tuple[tuple[int, ...], ...]:
    groups: dict[tuple, list[int]] = defaultdict(list)
    for identifier, key in keys.items():
        groups[key].append(identifier)
    return tuple(sorted(tuple(sorted(g)) for g in groups.values() if len(g) > 1))


class _Matcher:
    def __init__(
        self, bank: Sequence[OfxTransaction], ledger: Sequence[CsvRow], window: int, sign: int
    ) -> None:
        self.bank = {item.position: item for item in bank}
        self.ledger = {row.line: row for row in ledger}
        self.window = window
        self.amounts = {line: row.amount * sign for line, row in self.ledger.items()}
        self.matches: list[Match] = []

        # referência do documento -> linhas do razão; lançamento do extrato -> linhas citadas
        by_reference: dict[str, set[int]] = defaultdict(set)
        for line, row in self.ledger.items():
            if reference := _reference(row.document):
                by_reference[reference].add(line)
        self.cited = {
            position: {
                line for ref in _bank_references(item) for line in by_reference.get(ref, ())
            }
            for position, item in self.bank.items()
        }

        by_amount: dict[Decimal, list[int]] = defaultdict(list)
        for line, amount in self.amounts.items():
            by_amount[amount].append(line)
        self.edges: list[tuple[int, int]] = []
        for position, item in self.bank.items():
            for line in by_amount.get(item.amount, ()):
                if self._gap(position, line) <= window:
                    self.edges.append((position, line))
            if len(self.edges) > MAX_CANDIDATE_PAIRS:
                raise MatchingError("too_many_candidates")

    def _gap(self, position: int, line: int) -> int:
        return abs((self.bank[position].date - self.ledger[line].date).days)

    def _add(self, kind: Kind, basis: Basis, bank: list[int], ledger: list[int]) -> None:
        difference = sum((self.amounts[i] for i in ledger), Decimal(0)) - sum(
            (self.bank[i].amount for i in bank), Decimal(0)
        )
        self.matches.append(
            Match(kind, basis, tuple(sorted(bank)), tuple(sorted(ledger)), difference)
        )
        for position in bank:
            del self.bank[position]
        for line in ledger:
            del self.ledger[line]

    def _open_edges(self) -> list[tuple[int, int]]:
        return [(b, l) for b, l in self.edges if b in self.bank and l in self.ledger]

    def one_to_one(self, basis: Basis) -> None:
        accepted = [
            (b, l)
            for b, l in self._open_edges()
            if (basis != "reference" or l in self.cited[b])
            and (basis != "same_day" or self._gap(b, l) == 0)
        ]
        bank_count: dict[int, int] = defaultdict(int)
        ledger_count: dict[int, int] = defaultdict(int)
        for b, l in accepted:
            bank_count[b] += 1
            ledger_count[l] += 1
        for b, l in sorted(accepted):
            if bank_count[b] == 1 and ledger_count[l] == 1:
                self._add("one_to_one", basis, [b], [l])

    def _same_sign(self, position: int, line: int) -> bool:
        return (self.bank[position].amount < 0) == (self.amounts[line] < 0)

    def by_reference(self) -> None:
        # Um lançamento do extrato que quita vários documentos.
        for position in sorted(self.bank):
            lines = sorted(l for l in self.cited[position] if l in self.ledger)
            if (
                len(lines) > 1
                and all(self._same_sign(position, l) for l in lines)
                and all(self._gap(position, l) <= REFERENCE_WINDOW_DAYS for l in lines)
                and sum(self.amounts[l] for l in lines) == self.bank[position].amount
            ):
                self._add("grouped", "reference", [position], lines)

        # Um documento citado por um ou mais lançamentos do extrato.
        payments: dict[int, list[int]] = defaultdict(list)
        for position in sorted(self.bank):
            lines = [l for l in self.cited[position] if l in self.ledger]
            if (
                len(lines) == 1  # documento repetido no razão fica sem sugestão
                and self._same_sign(position, lines[0])
                and self._gap(position, lines[0]) <= REFERENCE_WINDOW_DAYS
            ):
                payments[lines[0]].append(position)
        for line, positions in sorted(payments.items()):
            paid = abs(sum(self.bank[p].amount for p in positions))
            owed = abs(self.amounts[line])
            if paid < owed:
                kind: Kind = "partial"
            elif paid > owed:
                kind = "amount_divergence"
            elif len(positions) > 1:
                kind = "grouped"
            elif self._gap(positions[0], line) > self.window:
                kind = "date_divergence"
            else:
                continue  # par exato disputado: segue para a marcação de ambiguidade
            self._add(kind, "reference", positions, [line])

    def ambiguities(self) -> list[Ambiguity]:
        bank: dict[int, list[int]] = defaultdict(list)
        ledger: dict[int, list[int]] = defaultdict(list)
        for b, l in self._open_edges():
            bank[b].append(l)
            ledger[l].append(b)
        return [
            Ambiguity(side, item, tuple(sorted(candidates)))
            for side, found in (("bank", bank), ("ledger", ledger))
            for item, candidates in sorted(found.items())
        ]


def reconcile(
    bank: Sequence[OfxTransaction],
    ledger: Sequence[CsvRow],
    *,
    window_days: int = DEFAULT_WINDOW_DAYS,
    ledger_sign: Literal["same", "inverted"] = "same",
) -> Reconciliation:
    """`ledger_sign="inverted"`: o razão exporta pagamentos como valores positivos."""
    if not 0 <= window_days <= MAX_WINDOW_DAYS:
        raise MatchingError("invalid_window")
    if len({item.currency for item in bank}) > 1:
        raise MatchingError("multiple_currencies")

    duplicate_bank = _duplicates(
        {i.position: (i.statement, i.date, i.amount, i.name, i.memo) for i in bank}
    )
    duplicate_ledger = _duplicates(
        {r.line: (r.date, r.amount, r.document, r.counterparty, r.description) for r in ledger}
    )

    matcher = _Matcher(bank, ledger, window_days, -1 if ledger_sign == "inverted" else 1)
    matcher.one_to_one("reference")
    matcher.by_reference()
    matcher.one_to_one("same_day")
    matcher.one_to_one("date_window")

    ambiguous = matcher.ambiguities()
    contested = {(a.side, a.item) for a in ambiguous}
    return Reconciliation(
        matches=tuple(sorted(matcher.matches, key=lambda m: (m.bank, m.ledger))),
        ambiguous=tuple(ambiguous),
        unmatched_bank=tuple(sorted(i for i in matcher.bank if ("bank", i) not in contested)),
        unmatched_ledger=tuple(
            sorted(i for i in matcher.ledger if ("ledger", i) not in contested)
        ),
        duplicate_bank=duplicate_bank,
        duplicate_ledger=duplicate_ledger,
    )
