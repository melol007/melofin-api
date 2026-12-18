"""Planejador de metas: aportes mensais, juros compostos e tributos na data do resgate.

Convenções:

- O valor inicial entra no mês zero; os aportes, ao fim de cada mês.
- As taxas informadas são mantidas constantes até o fim. Nenhuma taxa é presumida.
- Poupança: (1 + adicional) x (1 + TR) - 1 ao mês. Adicional de 0,5% se a meta Selic passar de
  8,5% a.a.; senão, (1 + 70% da Selic)^(1/12) - 1.
- CDB em % do CDI: fator diário (base 252) multiplicado pelo percentual, em meses de 21 dias úteis.
- Tesouro Selic: (1 + Selic)^(1/12) - 1, sem ágio, deságio ou spread.
- Resgate total no fim. Cada aporte tem o próprio prazo, de `meses x 365 / 12` dias corridos,
  que define IOF e IR. O IR incide sobre o rendimento já descontado do IOF.
- Custódia do Tesouro Selic: acumulada por mês sobre o que passar do limite isento. Não reduz a
  base do IR (critério conservador).
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, localcontext
from pathlib import Path
from typing import Any

RULES_PATH = Path(__file__).resolve().parents[2] / "rules" / "pf" / "investments.json"
RULES: Mapping[str, Any] = json.loads(RULES_PATH.read_text(encoding="utf-8"))

CENT = Decimal("0.01")
MAX_MONTHS = 600
_PRECISION = 40


@dataclass(frozen=True)
class Product:
    key: str
    monthly_rate: Decimal  # fração
    taxed: bool
    custody: bool = False


@dataclass(frozen=True)
class Outcome:
    months: int
    total_contributed: Decimal
    gross_balance: Decimal
    iof: Decimal
    income_tax: Decimal
    custody_fee: Decimal

    @property
    def net_balance(self) -> Decimal:
        return self.gross_balance - self.iof - self.income_tax - self.custody_fee

    @property
    def net_gain(self) -> Decimal:
        return self.net_balance - self.total_contributed


def _cents(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def holding_days(months: int) -> int:
    return months * 365 // 12


def income_tax_rate(days: int) -> Decimal:
    for bracket in RULES["income_tax_brackets"]:
        if bracket["max_days"] is None or days <= bracket["max_days"]:
            return Decimal(bracket["rate_percent"]) / 100
    raise ValueError("tabela de IR sem faixa final")


def iof_rate(days: int) -> Decimal:
    """Parcela do rendimento retida. Do 30º dia em diante, zero."""
    table = RULES["iof_percent_of_yield_by_day"]
    if days >= len(table):
        return Decimal(0)
    return Decimal(table[max(days, 1) - 1]) / 100


def savings_monthly_rate(selic_percent: Decimal, tr_monthly_percent: Decimal) -> Decimal:
    rules = RULES["savings"]
    with localcontext(prec=_PRECISION):
        if selic_percent > Decimal(rules["selic_threshold_percent"]):
            additional = Decimal(rules["fixed_monthly_percent"]) / 100
        else:
            annual = selic_percent / 100 * Decimal(rules["selic_share"])
            additional = (1 + annual) ** (Decimal(1) / 12) - 1
        return (1 + additional) * (1 + tr_monthly_percent / 100) - 1


def cdb_monthly_rate(cdi_percent: Decimal, percent_of_cdi: Decimal) -> Decimal:
    with localcontext(prec=_PRECISION):
        daily = (1 + cdi_percent / 100) ** (Decimal(1) / 252) - 1
        return (1 + daily * percent_of_cdi / 100) ** 21 - 1


def annual_to_monthly(annual_percent: Decimal) -> Decimal:
    with localcontext(prec=_PRECISION):
        return (1 + annual_percent / 100) ** (Decimal(1) / 12) - 1


def build_products(
    selic: Decimal | None, tr: Decimal | None, cdi: Decimal | None, cdb_share: Decimal | None
) -> list[Product]:
    """Só entram os produtos cujas taxas foram informadas."""
    products = []
    if selic is not None and tr is not None:
        products.append(Product("poupanca", savings_monthly_rate(selic, tr), taxed=False))
    if cdi is not None and cdb_share is not None:
        products.append(Product("cdb", cdb_monthly_rate(cdi, cdb_share), taxed=True))
    if selic is not None:
        rate = annual_to_monthly(selic)
        products.append(Product("tesouro_selic", rate, taxed=True, custody=True))
    return products


def _factors(rate: Decimal, months: int) -> list[Decimal]:
    factors = [Decimal(1)]
    for _ in range(months):
        factors.append(factors[-1] * (1 + rate))
    return factors


def _custody(product: Product, initial: Decimal, contribution: Decimal, months: int) -> list[Decimal]:
    """Custódia acumulada ao fim de cada mês (posição 0 = mês zero)."""
    accrued = [Decimal(0)]
    if not product.custody:
        return accrued * (months + 1)
    rules = RULES["selic_treasury_custody"]
    monthly = Decimal(rules["annual_percent"]) / 100 / 12
    exempt = Decimal(rules["exempt_up_to"])
    balance = initial
    for _ in range(months):
        balance = balance * (1 + product.monthly_rate) + contribution
        accrued.append(accrued[-1] + max(balance - exempt, Decimal(0)) * monthly)
    return accrued


def _redeem(
    product: Product,
    initial: Decimal,
    contribution: Decimal,
    months: int,
    factors: list[Decimal],
    custody: Decimal,
) -> Outcome:
    gross = iof = tax = Decimal(0)
    # (valor aplicado, idade em meses): o inicial e um aporte ao fim de cada mês
    tranches = [(initial, months)] + [(contribution, months - m) for m in range(1, months + 1)]
    for amount, age in tranches:
        value = amount * factors[age]
        gross += value
        earned = value - amount
        if product.taxed and earned > 0:
            days = holding_days(age)
            tranche_iof = earned * iof_rate(days)
            iof += tranche_iof
            tax += (earned - tranche_iof) * income_tax_rate(days)
    return Outcome(
        months=months,
        total_contributed=_cents(initial + contribution * months),
        gross_balance=_cents(gross),
        iof=_cents(iof),
        income_tax=_cents(tax),
        custody_fee=_cents(custody),
    )


def project(product: Product, initial: Decimal, contribution: Decimal, months: int) -> Outcome:
    with localcontext(prec=_PRECISION):
        factors = _factors(product.monthly_rate, months)
        custody = _custody(product, initial, contribution, months)[months]
        return _redeem(product, initial, contribution, months, factors, custody)


def required_contribution(
    product: Product, initial: Decimal, target: Decimal, months: int
) -> Decimal:
    """Menor aporte, em centavos, cujo saldo líquido alcança a meta no prazo."""
    low, high = 0, int(target / CENT)  # o último aporte, sozinho, já alcança a meta
    while low < high:
        middle = (low + high) // 2
        if project(product, initial, middle * CENT, months).net_balance >= target:
            high = middle
        else:
            low = middle + 1
    return low * CENT


def months_to_target(
    product: Product, initial: Decimal, contribution: Decimal, target: Decimal
) -> int | None:
    """Primeiro mês em que o saldo líquido alcança a meta; None se passar de MAX_MONTHS."""
    with localcontext(prec=_PRECISION):
        factors = _factors(product.monthly_rate, MAX_MONTHS)
        custody = _custody(product, initial, contribution, MAX_MONTHS)
        for months in range(MAX_MONTHS + 1):
            gross = initial * factors[months] + sum(contribution * f for f in factors[:months])
            if _cents(gross) < target:  # o líquido nunca passa do bruto
                continue
            outcome = _redeem(
                product, initial, contribution, months, factors, custody[months]
            )
            if outcome.net_balance >= target:
                return months
    return None


def evolution(
    product: Product, initial: Decimal, contribution: Decimal, months: int
) -> list[tuple[int, Decimal, Decimal]]:
    """(mês, total aplicado, saldo bruto) de cada mês."""
    with localcontext(prec=_PRECISION):
        balance = initial
        points = []
        for month in range(1, months + 1):
            balance = balance * (1 + product.monthly_rate) + contribution
            points.append((month, _cents(initial + contribution * month), _cents(balance)))
    return points
