"""Contratos dos serviços de Pessoa Física. Valores monetários saem como string decimal."""

from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.modules.pf.financing import MAX_TERM_MONTHS, Strategy, System
from app.modules.pf.goals import MAX_MONTHS

FINANCING_LIMITATIONS = [
    "Simulação: não é proposta, oferta nem aprovação de crédito.",
    "Não inclui seguros, tarifas, IOF ou correção do saldo (TR, IPCA); não é o CET.",
    "O contrato da instituição pode usar outra data, contagem de dias ou arredondamento.",
]

Money = Annotated[Decimal, Field(le=Decimal("1000000000"), decimal_places=2)]


class _Input(BaseModel):
    # Campo desconhecido é recusado: o servidor recalcula tudo.
    model_config = ConfigDict(extra="forbid")


AssetType = Literal["auto", "imovel"]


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
    asset_type: AssetType | None = Field(default=None, description="Só identifica a simulação")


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


class AmortizationImpact(BaseModel):
    strategy: Strategy
    months_reduced: int
    interest_saved: Decimal
    reference_month: int | None = Field(description="Mês seguinte à última amortização extra")
    payment_without_extra: Decimal | None
    payment_with_extra: Decimal | None
    payment_reduction: Decimal = Field(description="Queda da parcela no mês de referência")


class SystemResult(BaseModel):
    system: System
    summary: FinancingSummary
    income_commitment: IncomeCommitment | None
    extra_effect: ExtraEffect | None
    recommended_minimum_income: Decimal = Field(description="Maior parcela dividida por 30%")
    amortization_impact: AmortizationImpact | None
    schedule: list[ScheduleRow]


class FinancingResponse(BaseModel):
    rules_version: str = Field(description="Versão das fórmulas e arredondamentos")
    financed_amount: Decimal
    down_payment: Decimal
    monthly_rate_percent: Decimal = Field(description="Taxa mensal usada, arredondada")
    term_months: int
    asset_type: AssetType | None
    results: list[SystemResult]
    assumptions: list[str]
    limitations: list[str] = FINANCING_LIMITATIONS


GOALS_LIMITATIONS = [
    "Cenários ilustrativos: não são promessa de rendimento nem recomendação de investimento.",
    "As taxas informadas são mantidas constantes; na prática, elas mudam.",
    "Regras tributárias vigentes na data da consulta; mudanças futuras não são previstas.",
    "Não considera inflação, risco de crédito, cobertura do FGC, preço de mercado nem come-cotas.",
]

Rate = Annotated[Decimal, Field(ge=0, le=100, decimal_places=8)]


class GoalRates(_Input):
    """Taxas em %, informadas por quem chama. Cada cenário só é calculado com as suas."""

    selic_annual_percent: Rate | None = Field(
        default=None, description="Meta Selic ao ano; usada na poupança e no Tesouro Selic"
    )
    tr_monthly_percent: Rate | None = Field(
        default=None, le=5, description="TR ao mês; obrigatória na poupança (pode ser 0)"
    )
    cdi_annual_percent: Rate | None = None
    cdb_percent_of_cdi: Rate | None = Field(default=None, le=300, description="Ex.: 100")


class GoalRequest(_Input):
    initial_amount: Money = Field(default=Decimal(0), ge=0)
    monthly_contribution: Money | None = Field(default=None, ge=0)
    months: int | None = Field(default=None, ge=1, le=MAX_MONTHS)
    target_amount: Money | None = Field(default=None, gt=0, description="Meta líquida")
    rates: GoalRates

    @model_validator(mode="after")
    def two_of_three(self) -> "GoalRequest":
        given = (self.monthly_contribution, self.months, self.target_amount)
        if sum(value is not None for value in given) < 2:
            raise ValueError("informe ao menos dois: aporte, prazo e meta")
        return self


class EvolutionPoint(BaseModel):
    month: int
    contributed: Decimal
    gross_balance: Decimal


class ActionPlan(BaseModel):
    """Como chegar à meta não alcançada no prazo informado."""

    shortfall: Decimal = Field(description="Quanto falta no saldo líquido ao fim do prazo")
    required_contribution: Decimal = Field(description="Aporte mensal para cumprir o prazo")
    months_needed: int | None = Field(
        description="Prazo mantendo o aporte informado; nulo se passar do limite"
    )


class Scenario(BaseModel):
    product: Literal["poupanca", "cdb", "tesouro_selic"]
    monthly_rate_percent: Decimal = Field(description="Taxa mensal usada, arredondada")
    target_reached: bool | None = Field(description="Nulo quando não há meta")
    months: int | None = Field(description="Nulo se a meta não for alcançada no limite")
    monthly_contribution: Decimal
    total_contributed: Decimal | None
    gross_balance: Decimal | None
    iof: Decimal | None
    income_tax: Decimal | None
    custody_fee: Decimal | None
    net_balance: Decimal | None
    net_gain: Decimal | None
    action_plan: ActionPlan | None = None
    evolution: list[EvolutionPoint] = Field(description="Saldo bruto, antes de tributos e custódia")


class RuleSource(BaseModel):
    id: str
    title: str
    url: str


class GoalResponse(BaseModel):
    rules_version: str
    rules_consulted_on: str
    solved_for: Literal["balance", "monthly_contribution", "months"]
    scenarios: list[Scenario]
    sources: list[RuleSource]
    assumptions: list[str]
    limitations: list[str] = GOALS_LIMITATIONS
