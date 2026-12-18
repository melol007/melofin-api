"""Audit Lens: sinais de triagem sobre lançamentos e amostragem reproduzível.

Um sinal indica o que olhar primeiro; não prova erro nem fraude. Os resultados identificam
lançamentos pela linha do arquivo, sem repetir nomes ou textos.
"""

import hashlib
from collections import defaultdict
from collections.abc import Hashable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from statistics import median
from typing import Literal

from app.modules.reconciliation.csv_parser import CsvRow

# Aumente ao mudar critérios, limiares ou heurísticas: a resposta informa a versão usada.
RULES_VERSION = "2026.12.18-1"
# Escore z modificado (Iglewicz e Hoaglin): 0,6745 * (x - mediana) / MAD > 3,5
_MAD_SCALE = Decimal("0.6745")
MIN_OUTLIER_ROWS = 10
MIN_BENFORD_ROWS = 300  # critério interno: amostras menores oscilam demais
MAX_SAMPLE_SIZE = 500
MIN_ROUND_MULTIPLE = Decimal("0.01")  # os valores do CSV têm no máximo centavos
_FOUR_PLACES = Decimal("0.0001")

Code = Literal[
    "exact_duplicate",
    "repeated_document",
    "high_amount_outlier",
    "weekend_entry",
    "round_amount",
    "counterparty_concentration",
    "account_concentration",
]


class AuditError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class AuditParameters:
    seed: int = 0
    sample_size: int = 25
    outlier_threshold: Decimal = Decimal("3.5")
    round_multiple: Decimal = Decimal("1000")
    concentration_threshold: Decimal = Decimal("0.20")  # fração do valor absoluto total

    def __post_init__(self) -> None:
        if not (
            0 <= self.sample_size <= MAX_SAMPLE_SIZE
            and self.outlier_threshold > 0
            and self.round_multiple >= MIN_ROUND_MULTIPLE
            and 0 < self.concentration_threshold <= 1
        ):
            raise AuditError("invalid_parameters")


@dataclass(frozen=True)
class Finding:
    code: Code
    lines: tuple[int, ...]
    metric: Decimal | None = None  # escore do atípico ou fração concentrada


@dataclass(frozen=True)
class Benford:
    status: Literal["exploratory_signal", "insufficient_data"]
    rows: int
    observed: tuple[Decimal, ...] = ()  # proporção do primeiro dígito, de 1 a 9
    expected: tuple[Decimal, ...] = ()
    mean_absolute_deviation: Decimal | None = None


@dataclass(frozen=True)
class AuditReport:
    total_absolute: Decimal
    findings: tuple[Finding, ...]
    not_evaluated: tuple[str, ...]  # verificações sem dados suficientes
    benford: Benford
    sample: tuple[int, ...]


def _groups(pairs: Sequence[tuple[Hashable, int]]) -> list[tuple[int, ...]]:
    grouped: dict[Hashable, list[int]] = defaultdict(list)
    for key, line in pairs:
        grouped[key].append(line)
    return sorted(tuple(sorted(lines)) for lines in grouped.values() if len(lines) > 1)


def _name(value: str | None) -> str:
    return " ".join((value or "").casefold().split())


def _duplicates(rows: Sequence[CsvRow]) -> list[Finding]:
    exact = _groups(
        [
            (
                (
                    r.date,
                    r.amount,
                    _name(r.document),
                    _name(r.counterparty),
                    _name(r.account),
                    _name(r.description),
                ),
                r.line,
            )
            for r in rows
        ]
    )
    repeated = _groups(
        [
            ((_name(r.document), _name(r.counterparty), r.amount), r.line)
            for r in rows
            if r.document and r.counterparty
        ]
    )
    return [Finding("exact_duplicate", lines) for lines in exact] + [
        # O grupo idêntico já foi apontado acima.
        Finding("repeated_document", lines)
        for lines in repeated
        if lines not in exact
    ]


def _outliers(rows: Sequence[CsvRow], threshold: Decimal) -> list[Finding] | None:
    if len(rows) < MIN_OUTLIER_ROWS:
        return None
    center = median(abs(r.amount) for r in rows)
    spread = median(abs(abs(r.amount) - center) for r in rows)
    if spread == 0:
        return None
    scores = ((r.line, _MAD_SCALE * (abs(r.amount) - center) / spread) for r in rows)
    return [
        Finding("high_amount_outlier", (line,), score.quantize(_FOUR_PLACES))
        for line, score in sorted(scores)
        if score > threshold
    ]


def _concentration(
    rows: Sequence[CsvRow],
    total: Decimal,
    threshold: Decimal,
    attribute: Literal["counterparty", "account"],
) -> list[Finding]:
    code: Code = f"{attribute}_concentration"
    grouped: dict[str, list[CsvRow]] = defaultdict(list)
    for row in rows:
        if value := getattr(row, attribute):
            grouped[_name(value)].append(row)
    findings = []
    for members in grouped.values():
        share = sum((abs(r.amount) for r in members), Decimal(0)) / total
        if share > threshold:
            lines = tuple(sorted(r.line for r in members))
            findings.append(Finding(code, lines, share.quantize(_FOUR_PLACES)))
    return sorted(findings, key=lambda f: f.lines)


def _benford(rows: Sequence[CsvRow]) -> Benford:
    digits = [next(c for c in f"{abs(r.amount):f}" if c in "123456789") for r in rows if r.amount]
    if len(digits) < MIN_BENFORD_ROWS:
        return Benford("insufficient_data", len(digits))
    observed = [Decimal(digits.count(str(d))) / len(digits) for d in range(1, 10)]
    expected = [(1 + Decimal(1) / d).log10() for d in range(1, 10)]
    deviation = sum(abs(o - e) for o, e in zip(observed, expected)) / 9
    return Benford(
        "exploratory_signal",
        len(digits),
        tuple(o.quantize(_FOUR_PLACES) for o in observed),
        tuple(e.quantize(_FOUR_PLACES) for e in expected),
        deviation.quantize(_FOUR_PLACES),
    )


def draw_sample(rows: Sequence[CsvRow], seed: int, size: int) -> tuple[int, ...]:
    """Ordena por SHA-256 de `seed:linha`: não depende da ordem nem da versão do Python."""
    ranked = sorted(
        (r.line for r in rows),
        key=lambda line: hashlib.sha256(f"{seed}:{line}".encode()).digest(),
    )
    return tuple(sorted(ranked[:size]))


def analyze_journal(
    rows: Sequence[CsvRow], parameters: AuditParameters = AuditParameters()
) -> AuditReport:
    total = sum((abs(r.amount) for r in rows), Decimal(0))
    not_evaluated = []

    findings = _duplicates(rows)
    outliers = _outliers(rows, parameters.outlier_threshold)
    if outliers is None:
        not_evaluated.append("high_amount_outlier")
    else:
        findings += outliers

    # Sábado e domingo; feriados não são considerados.
    weekend = tuple(sorted(r.line for r in rows if r.date.weekday() >= 5))
    if weekend:
        findings.append(Finding("weekend_entry", weekend))
    rounded = tuple(
        sorted(r.line for r in rows if r.amount and r.amount % parameters.round_multiple == 0)
    )
    if rounded:
        findings.append(Finding("round_amount", rounded))

    for attribute in ("counterparty", "account"):
        if total and any(getattr(r, attribute) for r in rows):
            findings += _concentration(
                rows, total, parameters.concentration_threshold, attribute
            )
        else:
            not_evaluated.append(f"{attribute}_concentration")

    return AuditReport(
        total_absolute=total,
        findings=tuple(findings),
        not_evaluated=tuple(not_evaluated),
        benford=_benford(rows),
        sample=draw_sample(rows, parameters.seed, parameters.sample_size),
    )
