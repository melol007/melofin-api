"""Fatura contra a renda mensal, com a referência de orçamento 50/30/20.

Os tetos por categoria são uma referência de organização, não uma recomendação financeira.
"""

from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal

# categoria: (grupo, teto em % da renda líquida)
CATEGORY_LIMITS = {
    "alimentacao": ("essenciais", 15), "moradia": ("essenciais", 30),
    "transporte": ("essenciais", 15), "saude": ("essenciais", 10),
    "educacao": ("essenciais", 10), "lazer": ("estilo_de_vida", 10),
    "assinaturas": ("estilo_de_vida", 5), "compras": ("estilo_de_vida", 10),
    "seguros": ("essenciais", 10),
    "tarifas": ("estilo_de_vida", 1), "outros": ("estilo_de_vida", 5),
}  # fmt: skip
GROUP_LIMITS = {"essenciais": 50, "estilo_de_vida": 30, "poupanca": 20}
NOTE = (
    "Referência 50/30/20 sobre a renda líquida informada. Só entra o que está na fatura: "
    "despesas fora do cartão não são consideradas. Não é recomendação financeira."
)
_CENT = Decimal("0.01")


def months_covered(days: int) -> int:
    """Uma fatura cruza dois meses do calendário; só períodos longos viram média mensal."""
    return 1 if days <= 45 else max(1, round(days / 30))


def analyze(
    total: Decimal,
    categories: Sequence[tuple[str, Decimal]],
    income: Decimal,
    days: int,
) -> dict:
    months = months_covered(days)

    def share(value: Decimal) -> Decimal:
        return (value * 100 / income).quantize(_CENT, ROUND_HALF_UP)

    def monthly(value: Decimal) -> Decimal:
        return (value / months).quantize(_CENT, ROUND_HALF_UP)

    rows, groups = [], dict.fromkeys(("essenciais", "estilo_de_vida"), Decimal(0))
    for name, value in categories:
        if value <= 0:
            continue
        group, limit = CATEGORY_LIMITS.get(name, CATEGORY_LIMITS["outros"])
        amount = monthly(value)
        groups[group] += amount
        rows.append({
            "name": name, "group": group, "monthly_total": amount, "percent": share(amount),
            "limit_percent": Decimal(limit),
            "status": "equilibrada" if amount * 100 <= income * limit else "atencao",
        })  # fmt: skip

    spent = monthly(total)
    remaining = income - spent
    summary = [
        {
            "name": name, "percent": share(value), "limit_percent": Decimal(GROUP_LIMITS[name]),
            "status": "equilibrada" if value * 100 <= income * GROUP_LIMITS[name] else "atencao",
        }
        for name, value in groups.items()
    ]  # fmt: skip
    # Poupança é o que sobra depois da fatura: aqui a referência é um mínimo.
    left = max(remaining, Decimal(0))
    summary.append({
        "name": "poupanca", "percent": share(left),
        "limit_percent": Decimal(GROUP_LIMITS["poupanca"]),
        "status": "equilibrada" if left * 100 >= income * GROUP_LIMITS["poupanca"] else "atencao",
    })  # fmt: skip
    return {
        "monthly_income": income, "invoice_total": total, "months_considered": months,
        "monthly_total": spent, "committed_percent": share(spent), "remaining": remaining,
        "categories": rows, "groups": summary, "note": NOTE,
    }  # fmt: skip
