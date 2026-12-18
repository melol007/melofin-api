"""Contratos dos serviços de Pessoa Física. Valores monetários saem como string decimal."""

from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.pf.financing import MAX_TERM_MONTHS, Strategy, System

FINANCING_LIMITATIONS = [
    "Simulação: não é proposta, oferta nem aprovação de crédito.",
    "Não inclui seguros, tarifas, IOF ou correção do saldo (TR, IPCA); não é o CET.",
    "O contrato da instituição pode usar outra data, contagem de dias ou arredondamento.",
]

Money = Annotated[Decimal, Field(le=Decimal("1000000000"), decimal_places=2)]


class _Input(BaseModel):
    # Campo desconhecido é recusado: o servidor recalcula tudo.
    model_config = ConfigDict(extra="forbid")


class ExtraAmortization(_Input):
    month: int = Field(ge=1, le=MAX_TERM_MONTHS, description="Depois da parcela deste mês")
    amount: Money = Field(gt=0)


class FinancingRequest(_Input):
    asset_value: Money = Field(gt=0, description="Valor do bem")
    down_payment: Money = Field(default=Decimal(0), ge=0, description="Entrada")
    rate_percent: Decimal = Field(
        ge=0, le=1000, decimal_places=8, description="Taxa de juros em %; 1 significa 1%"
    )
    rate_period: Literal["monthly", "annual"]
    annual_rate_type: Literal["effective", "nominal"] = Field(
        default="effective", description="Usado só com taxa anual"
    )
    term_months: int = Field(ge=1, le=MAX_TERM_MONTHS)
    system: Literal["sac", "price", "both"] = "both"
    extra_amortizations: list[ExtraAmortization] = Field(default=[], max_length=MAX_TERM_MONTHS)
    extra_strategy: Strategy = "reduce_term"
    monthly_income: Money | None = Field(default=None, gt=0)


class _FromDomain(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ScheduleRow(_FromDomain):
    month: int
    payment: Decimal = Field(description="Parcela do mês, sem a amortização extra")
    interest: Decimal
    amortization: Decimal
    extra_amortization: Decimal
    balance: Decimal


class FinancingSummary(BaseModel):
    months: int
    first_payment: Decimal
    last_payment: Decimal
    highest_payment: Decimal
    total_interest: Decimal
    total_extra_amortization: Decimal
    total_paid: Decimal = Field(description="Parcelas mais amortizações extras")
    total_cost: Decimal = Field(description="Entrada mais total pago")


class IncomeCommitment(BaseModel):
    first_payment_percent: Decimal
    highest_payment_percent: Decimal
    note: str = "Estimativa sobre a renda informada; não é aprovação de crédito."


class ExtraEffect(BaseModel):
    without_extra: FinancingSummary
    interest_saved: Decimal
    months_saved: int


class SystemResult(BaseModel):
    system: System
    summary: FinancingSummary
    income_commitment: IncomeCommitment | None
    extra_effect: ExtraEffect | None
    schedule: list[ScheduleRow]


class FinancingResponse(BaseModel):
    rules_version: str = Field(description="Versão das fórmulas e arredondamentos")
    financed_amount: Decimal
    down_payment: Decimal
    monthly_rate_percent: Decimal = Field(description="Taxa mensal usada, arredondada")
    term_months: int
    results: list[SystemResult]
    assumptions: list[str]
    limitations: list[str] = FINANCING_LIMITATIONS
