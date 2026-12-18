"""Contrato do three-way match. Fornecedor, CNPJ e textos dos arquivos não são devolvidos."""

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.ap.three_way import Check, Notice, Settlement

LIMITATIONS = [
    "Triagem para revisão: nada é pago, baixado ou dado como conciliado.",
    "Retenções, descontos e juros aparecem como divergência de valor.",
    "O título é ligado à nota pelo primeiro número do documento.",
    "O sinal dos títulos é o do saldo do CSV; o sinal oposto é tratado como estorno.",
    "Estorno só é abatido na liquidação quando há um único título com o mesmo documento.",
    "Nota de ajuste, devolução, crédito ou débito não é relacionada como compra.",
    "Não há validação de XSD, assinatura ou autorização na SEFAZ.",
]


class _FromDomain(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class InvoiceSource(BaseModel):
    index: int = Field(description="Posição do XML no arquivo, a partir de 0")
    sha256: str
    error_code: str | None = Field(default=None, description="XML rejeitado")
    number: str | None = None
    masked_access_key: str | None = None
    total: Decimal | None = None
    parse_issues: int = 0


class InvoiceMatch(_FromDomain):
    index: int = Field(description="Mesmo índice de `documents`")
    duplicate_of: int | None
    payable_lines: list[int]
    supplier: Check
    document: Check
    amount: Check
    due_date: Check
    settlement: Settlement
    amount_difference: Decimal | None = Field(description="Títulos menos vNF", examples=["-0.01"])
    payments: list[int] = Field(description="Posições no OFX")
    notices: list[Notice] = []


class PayableOut(_FromDomain):
    line: int
    date: date
    due_date: date | None
    amount: Decimal
    settlement: Settlement
    payments: list[int]


class PaymentOut(_FromDomain):
    position: int
    date: date
    amount: Decimal


class RowIssueOut(BaseModel):
    source: str = Field(examples=["csv", "ofx"])
    position: int = Field(description="Linha do CSV ou posição no OFX")
    code: str


class ThreeWayResponse(BaseModel):
    rules_version: str = Field(description="Versão dos critérios usados nesta análise")
    matching_rules_version: str = Field(description="Versão da conciliação usada na liquidação")
    sources: list[str] = Field(examples=[["xml", "csv", "ofx"]])
    documents: list[InvoiceSource]
    invoices: list[InvoiceMatch]
    payables: list[PayableOut]
    payables_without_invoice: list[int]
    credit_lines: list[int] = Field(default=[], description="Linhas do CSV tratadas como estorno")
    ambiguous_payables: list[int]
    duplicate_payables: list[list[int]]
    unmatched_payments: list[PaymentOut]
    row_issues: list[RowIssueOut]
    incomplete: bool = Field(description="Há XML, linha ou lançamento que ficou fora da análise")
    limitations: list[str] = LIMITATIONS
