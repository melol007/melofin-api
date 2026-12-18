"""Contrato do Raio-X da Fatura. Valores saem como string decimal; compra é positiva."""

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

INVOICE_LIMITATIONS = [
    "Categorias são sugeridas por termos na descrição e podem estar erradas.",
    "PDF é lido por texto, sem OCR; o leiaute pode fazer linhas passarem despercebidas. "
    "Confira o total com o da fatura.",
    "Recorrências, valores atípicos e parcelas futuras são indícios, não confirmação.",
    "Nada é armazenado: cada envio é analisado sozinho. Não é recomendação financeira.",
]


class _FromDomain(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class InvoiceFile(BaseModel):
    index: int
    kind: Literal["csv", "ofx", "pdf"]
    sha256: str
    status: Literal["read", "duplicate_file"]
    entries: int


class InvoiceEntry(_FromDomain):
    id: int
    file: int
    position: int = Field(description="Linha no CSV ou no texto do PDF; ordem no OFX")
    date: date
    amount: Decimal = Field(description="Compra positiva; estorno e pagamento negativos")
    description: str
    merchant: str = Field(description="Descrição normalizada, sem parcela e números")
    kind: Literal["purchase", "refund", "payment"]
    category: str
    category_confidence: Literal["high", "medium", "low"]
    matched_rule: str | None = Field(description="Termo que definiu a categoria")
    installment_number: int | None
    installment_total: int | None
    duplicate_of: int | None
    duplicate_status: Literal["confirmed", "possible"] | None = Field(
        description="confirmed (mesmo FITID) sai das somas; possible continua somada"
    )
    atypical: bool


class InvoiceSummary(BaseModel):
    period_start: date
    period_end: date
    purchases: Decimal
    refunds: Decimal
    net_spending: Decimal = Field(description="Compras menos estornos; sem pagamentos")
    payments: Decimal
    future_installments: Decimal = Field(description="Estimativa de parcelas ainda a vencer")
    declared_total: Decimal | None
    difference_to_declared: Decimal | None = Field(description="net_spending - declared_total")


class Share(BaseModel):
    name: str
    total: Decimal
    count: int
    percent: Decimal = Field(description="Sobre a soma dos totais positivos")


class Recurrence(BaseModel):
    merchant: str
    months: list[str]
    typical_amount: Decimal
    confidence: Literal["high", "medium"]
    entries: list[int]


class BudgetMonth(BaseModel):
    month: str
    spent: Decimal
    budget: Decimal
    used_percent: Decimal
    exceeded: bool


class InvoiceIssue(BaseModel):
    file: int
    position: int
    code: str


class IncomeCategory(BaseModel):
    name: str
    group: Literal["essenciais", "estilo_de_vida"]
    monthly_total: Decimal
    percent: Decimal = Field(description="Da renda mensal")
    limit_percent: Decimal
    status: Literal["equilibrada", "atencao"]


class IncomeGroup(BaseModel):
    name: Literal["essenciais", "estilo_de_vida", "poupanca"]
    percent: Decimal
    limit_percent: Decimal = Field(description="Teto; em poupanca, é o mínimo")
    status: Literal["equilibrada", "atencao"]


class IncomeAnalysis(BaseModel):
    monthly_income: Decimal
    invoice_total: Decimal
    months_considered: int = Field(description="Acima de 45 dias, vale a média mensal")
    monthly_total: Decimal
    committed_percent: Decimal
    remaining: Decimal = Field(description="Renda menos a fatura mensal")
    categories: list[IncomeCategory]
    groups: list[IncomeGroup]
    note: str


class InvoiceResponse(BaseModel):
    rules_version: str
    files: list[InvoiceFile]
    summary: InvoiceSummary
    by_category: list[Share]
    by_month: list[Share]
    top_merchants: list[Share]
    top_merchants_percent: Decimal = Field(description="Concentração nos maiores")
    recurring: list[Recurrence]
    atypical: list[int]
    budget: list[BudgetMonth]
    entries: list[InvoiceEntry]
    issues: list[InvoiceIssue]
    income_analysis: IncomeAnalysis | None = None
    limitations: list[str] = INVOICE_LIMITATIONS
