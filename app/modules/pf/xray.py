"""Raio-X da fatura: normalização, categorias, duplicidades e indicadores.

Tudo é regra explícita e explicável: cada categoria cita o termo que a definiu.
"""

import json
import re
import unicodedata
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from statistics import median
from typing import Literal

from app.modules.pf.statement import PAYMENT, RawEntry

_RULES_PATH = Path(__file__).resolve().parents[2] / "rules" / "pf" / "categories.json"
RULES = json.loads(_RULES_PATH.read_text(encoding="utf-8"))
OTHER = "outros"

RECURRING_TOLERANCE = Decimal("0.10")  # variação de valor aceita entre meses
ATYPICAL_FACTOR = 3  # vezes a mediana das compras
ATYPICAL_FLOOR = Decimal("100.00")
ATYPICAL_MIN_PURCHASES = 8

_INSTALLMENT_WORD = re.compile(r"\bPARC(?:ELA)?\.?\s*(\d{1,2})\s*(?:/|DE)\s*(\d{1,2})\b")
_INSTALLMENT_END = re.compile(r"(?<![\d/])\(?(\d{1,2})/(\d{1,2})\)?$")

Kind = Literal["purchase", "refund", "payment"]
Confidence = Literal["high", "medium", "low"]


@dataclass
class Entry:
    id: int
    file: int
    position: int
    date: date
    amount: Decimal
    description: str = field(repr=False)
    merchant: str = field(repr=False)
    kind: Kind = "purchase"
    category: str = OTHER
    category_confidence: Confidence = "low"
    matched_rule: str | None = None
    installment_number: int | None = None
    installment_total: int | None = None
    duplicate_of: int | None = None
    duplicate_status: Literal["confirmed", "possible"] | None = None
    atypical: bool = False

    @property
    def counted(self) -> bool:
        """Entra nos gastos: pagamentos e repetições confirmadas ficam de fora."""
        return self.kind != "payment" and self.duplicate_status != "confirmed"


def normalize(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return " ".join(plain.upper().split())


def installment(text: str) -> tuple[int, int, str] | None:
    """(parcela, total, texto sem a marca), só quando os números fazem sentido."""
    match = _INSTALLMENT_WORD.search(text) or _INSTALLMENT_END.search(text)
    if not match:
        return None
    number, total = int(match[1]), int(match[2])
    if not 1 <= number <= total or total < 2:
        return None
    rest = (text[: match.start()] + text[match.end() :]).strip(" -*")
    return number, total, rest


def merchant_key(text: str) -> str:
    words = re.sub(r"[^A-Z0-9. ]+", " ", text).split()
    kept = [word for word in words if not any(char.isdigit() for char in word) or word[:2] == "99"]
    return " ".join(kept) or text


def _compile_terms() -> list[tuple[bool, str, str, re.Pattern[str]]]:
    terms = []
    for category, rules in RULES["categories"].items():
        for is_merchant, key in ((True, "merchants"), (False, "words"), (True, "prefixes")):
            for term in rules.get(key, ()):
                end = "" if term == "PSICOLOG" else r"(?![A-Z0-9])"
                # Termos curtos e comuns ("DIA", "99") só valem no começo da descrição,
                # depois de um eventual prefixo de maquininha como "PG *".
                start = r"^(?:[A-Z]{2,3} ?\* ?)?" if key == "prefixes" else r"(?<![A-Z0-9])"
                pattern = re.compile(rf"{start}{re.escape(term)}{end}")
                terms.append((is_merchant, category, term, pattern))
    return terms


_TERMS = _compile_terms()


def categorize(text: str) -> tuple[str, Confidence, str | None]:
    """Nome de estabelecimento vale mais que palavra genérica; o termo mais longo vence."""
    found = [  # (é estabelecimento, tamanho, categoria, termo)
        (is_merchant, len(term), category, term)
        for is_merchant, category, term, pattern in _TERMS
        if term in text and pattern.search(text)
    ]
    if not found:
        return OTHER, "low", None
    is_merchant, _, category, term = max(found)
    # Um termo contido no vencedor ("AMAZON" em "AMAZON PRIME") não é uma segunda opinião.
    rivals = {
        c for merchant, _, c, other in found if merchant == is_merchant and other not in term
    } - {category}
    if rivals:
        return category, "low", term
    return category, "high" if is_merchant else "medium", term


def build_entries(files: Sequence[Sequence[RawEntry]]) -> list[Entry]:
    entries = []
    for file_index, raw_entries in enumerate(files):
        for raw in raw_entries:
            text = normalize(raw.description)
            parcel = installment(text)
            merchant = merchant_key(parcel[2] if parcel else text)
            entry = Entry(
                id=len(entries),
                file=file_index,
                position=raw.position,
                date=raw.date,
                amount=raw.amount,
                description=raw.description,
                merchant=merchant,
            )
            if parcel:
                entry.installment_number, entry.installment_total = parcel[0], parcel[1]
            if raw.amount < 0:
                entry.kind = "payment" if PAYMENT.search(text) else "refund"
            if entry.kind != "payment":
                category = categorize(text)
                entry.category, entry.category_confidence, entry.matched_rule = category
            entries.append(entry)
    _mark_duplicates(entries, [raw.bank_id for items in files for raw in items])
    _mark_atypical(entries)
    return entries


def _mark_duplicates(entries: list[Entry], bank_ids: list[str | None]) -> None:
    """Mesmo FITID, data e valor: confirmada. Só dados iguais: possível (continua somada)."""
    by_id: dict[tuple, int] = {}
    by_data: dict[tuple, int] = {}
    for entry, bank_id in zip(entries, bank_ids, strict=True):
        data = (
            entry.date,
            entry.amount,
            normalize(entry.description),
            entry.installment_number,
        )
        identity = (bank_id, entry.date, entry.amount)
        if bank_id and identity in by_id:
            entry.duplicate_of, entry.duplicate_status = by_id[identity], "confirmed"
        elif data in by_data:
            entry.duplicate_of, entry.duplicate_status = by_data[data], "possible"
        if bank_id:
            by_id.setdefault(identity, entry.id)
        by_data.setdefault(data, entry.id)


def _mark_atypical(entries: list[Entry]) -> None:
    purchases = [e for e in entries if e.counted and e.kind == "purchase"]
    if len(purchases) < ATYPICAL_MIN_PURCHASES:
        return
    limit = max(median(e.amount for e in purchases) * ATYPICAL_FACTOR, ATYPICAL_FLOOR)
    for entry in purchases:
        entry.atypical = entry.amount > limit


def percent(part: Decimal, whole: Decimal) -> Decimal:
    if whole <= 0:
        return Decimal("0.00")
    return (max(part, Decimal(0)) * 100 / whole).quantize(Decimal("0.01"), ROUND_HALF_UP)


def totals_by(entries: Sequence[Entry], key) -> list[tuple[str, Decimal, int]]:
    totals: dict[str, Decimal] = defaultdict(Decimal)
    counts: dict[str, int] = defaultdict(int)
    for entry in entries:
        if entry.counted:
            totals[key(entry)] += entry.amount
            counts[key(entry)] += 1
    return [(name, total, counts[name]) for name, total in totals.items()]


def recurring(entries: Sequence[Entry]) -> list[dict]:
    """Mesmo estabelecimento e valor parecido em meses diferentes. Parcelas não contam."""
    groups: dict[str, list[Entry]] = defaultdict(list)
    for entry in entries:
        if entry.counted and entry.kind == "purchase" and not entry.installment_total:
            groups[entry.merchant].append(entry)
    found = []
    for merchant, items in groups.items():
        months = sorted({f"{e.date:%Y-%m}" for e in items})
        amounts = [e.amount for e in items]
        typical = median(amounts)
        if len(months) < 2 or max(amounts) - min(amounts) > typical * RECURRING_TOLERANCE:
            continue
        found.append(
            {
                "merchant": merchant,
                "months": months,
                "typical_amount": typical.quantize(Decimal("0.01"), ROUND_HALF_UP),
                "confidence": "high" if len(months) >= 3 else "medium",
                "entries": [e.id for e in items],
            }
        )
    return sorted(found, key=lambda item: -item["typical_amount"])


def future_installments(entries: Sequence[Entry]) -> Decimal:
    """Estimativa do que falta pagar: valor da parcela x parcelas restantes (a mais recente)."""
    latest: dict[tuple, Entry] = {}
    for entry in entries:
        if entry.counted and entry.kind == "purchase" and entry.installment_total:
            key = (entry.merchant, entry.amount, entry.installment_total)
            current = latest.get(key)
            if current is None or entry.installment_number > current.installment_number:
                latest[key] = entry
    return sum(
        (e.amount * (e.installment_total - e.installment_number) for e in latest.values()),
        Decimal("0.00"),
    )
