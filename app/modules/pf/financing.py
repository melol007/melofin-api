"""Simulação de financiamento pelos sistemas SAC e Price.

Convenções:

- Taxa anual `effective` é convertida por (1 + a)^(1/12) - 1; `nominal`, por a / 12.
- Parcelas mensais, a primeira um mês após a contratação (postecipadas).
- Juros do mês = saldo x taxa mensal, arredondados ao centavo (meio para cima).
- Parcela Price, PMT = P x i / (1 - (1 + i)^-n), e cota SAC, P / n, são arredondadas para o
  centavo acima. A última parcela quita o saldo, com o ajuste de centavos.
- Amortização extra entra depois da parcela do mês, limitada ao saldo. `reduce_term` mantém a
  parcela (Price) ou a cota (SAC); `reduce_payment` recalcula pelos meses que faltam.

Não há seguros, tarifas, impostos nem correção do saldo (TR, IPCA): não é o CET.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal, localcontext
from typing import Literal

# Aumente ao mudar fórmulas ou arredondamentos: a resposta informa a versão usada.
RULES_VERSION = "2026.12.18-1"

CENT = Decimal("0.01")
MIN_FINANCED = Decimal("100.00")
MAX_TERM_MONTHS = 420
MAX_MONTHLY_RATE = Decimal("1")  # 100% ao mês
# Na Price, o arredondamento da parcela se propaga por (1 + i)^n. Acima disto, o ajuste da
# última parcela deixaria de ser de centavos ou poucos reais.
MAX_PRICE_GROWTH = Decimal(1000)
_PRECISION = 40

System = Literal["sac", "price"]
Strategy = Literal["reduce_term", "reduce_payment"]


class FinancingError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Row:
    month: int
    payment: Decimal  # parcela do mês, sem a amortização extra
    interest: Decimal
    amortization: Decimal
    extra_amortization: Decimal
    balance: Decimal


@dataclass(frozen=True)
class Schedule:
    rows: tuple[Row, ...]

    @property
    def months(self) -> int:
        return len(self.rows)

    @property
    def total_interest(self) -> Decimal:
        return sum((r.interest for r in self.rows), Decimal(0))

    @property
    def total_extra(self) -> Decimal:
        return sum((r.extra_amortization for r in self.rows), Decimal(0))

    @property
    def total_paid(self) -> Decimal:
        return sum((r.payment for r in self.rows), Decimal(0)) + self.total_extra


def monthly_rate(
    rate_percent: Decimal,
    period: Literal["monthly", "annual"],
    annual_type: Literal["effective", "nominal"] = "effective",
) -> Decimal:
    """Taxa mensal em fração (0,01 = 1%)."""
    with localcontext(prec=_PRECISION):
        rate = rate_percent / 100
        if period == "annual":
            if annual_type == "nominal":
                rate = rate / 12
            else:
                rate = (1 + rate) ** (Decimal(1) / 12) - 1
    if not 0 <= rate <= MAX_MONTHLY_RATE:
        raise FinancingError("monthly_rate_out_of_range")
    return rate


def _quota(system: System, balance: Decimal, rate: Decimal, months: int) -> Decimal:
    """Parcela fixa (Price) ou amortização fixa (SAC) para quitar `balance` em `months`."""
    if system == "sac" or rate == 0:
        value = balance / months
    else:
        value = balance * rate / (1 - (1 + rate) ** -months)
    return value.quantize(CENT, rounding=ROUND_CEILING)


def build_schedule(
    system: System,
    principal: Decimal,
    rate: Decimal,
    term_months: int,
    extras: Mapping[int, Decimal] | None = None,
    strategy: Strategy = "reduce_term",
) -> Schedule:
    """`extras`: mês (a partir de 1) -> valor da amortização extraordinária."""
    if not 1 <= term_months <= MAX_TERM_MONTHS:
        raise FinancingError("term_out_of_range")
    extras = extras or {}
    with localcontext(prec=_PRECISION):
        if system == "price" and (1 + rate) ** term_months > MAX_PRICE_GROWTH:
            raise FinancingError("rate_term_out_of_range")

        balance = principal
        quota = _quota(system, principal, rate, term_months)
        rows: list[Row] = []
        for month in range(1, term_months + 1):
            interest = (balance * rate).quantize(CENT, rounding=ROUND_HALF_UP)
            amortization = quota if system == "sac" else quota - interest
            if month == term_months or amortization >= balance:
                amortization = balance
            balance -= amortization
            extra = min(extras.get(month, Decimal(0)), balance)
            balance -= extra
            rows.append(
                Row(month, amortization + interest, interest, amortization, extra, balance)
            )
            if balance == 0:
                break
            if extra and strategy == "reduce_payment":
                quota = _quota(system, balance, rate, term_months - month)
    return Schedule(tuple(rows))
