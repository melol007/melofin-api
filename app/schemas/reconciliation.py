"""Contrato da conciliação OFX x CSV. Textos dos arquivos não são devolvidos."""

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

LIMITATIONS = [
    "São sugestões para revisão: nenhum lançamento é dado como conciliado.",
    "Parciais e agrupamentos exigem o número do documento no texto do extrato.",
    "Colunas separadas de débito e crédito não são suportadas.",
]


class _FromDomain(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class BankEntry(_FromDomain):
    position: int = Field(description="Posição no OFX, a partir de 1")
    statement: int
    date: date
    amount: Decimal = Field(examples=["-150.00"])
    currency: str | None


class LedgerEntry(_FromDomain):
    line: int = Field(description="Linha no CSV")
    date: date
    amount: Decimal = Field(description="Valor como está no CSV", examples=["150.00"])


class MatchOut(_FromDomain):
    kind: Literal["one_to_one", "grouped", "partial", "amount_divergence", "date_divergence"]
    basis: Literal["reference", "same_day", "date_window"]
    bank: list[int]
    ledger: list[int]
    difference: Decimal = Field(description="Razão (com o sinal ajustado) menos extrato")


class AmbiguityOut(BaseModel):
    side: Literal["bank", "ledger"]
    item: int
    candidates: list[int]
    candidate_count: int = Field(description="Total, mesmo que a lista tenha sido cortada")


class BankIssue(_FromDomain):
    transaction: int
    code: str


class LedgerIssue(_FromDomain):
    line: int
    code: str


class Summary(BaseModel):
    bank_transactions: int
    ledger_rows: int
    matches: int
    ambiguous: int
    unmatched_bank: int
    unmatched_ledger: int
    rejected_bank: int = Field(description="Lançamentos do OFX ilegíveis, fora do matching")
    rejected_ledger: int = Field(description="Linhas do CSV ilegíveis, fora do matching")


class CsvInterpretation(BaseModel):
    delimiter: str
    decimal_format: Literal["br", "en"]
    date_format: Literal["iso", "dmy", "mdy"]
    ledger_sign: Literal["same", "inverted"]
    window_days: int


class ReconciliationResponse(BaseModel):
    rules_version: str = Field(description="Versão dos critérios usados nesta análise")
    summary: Summary
    interpretation: CsvInterpretation
    bank: list[BankEntry]
    ledger: list[LedgerEntry]
    matches: list[MatchOut]
    ambiguous: list[AmbiguityOut]
    unmatched_bank: list[int]
    unmatched_ledger: list[int]
    duplicate_bank: list[list[int]]
    duplicate_ledger: list[list[int]]
    bank_issues: list[BankIssue]
    ledger_issues: list[LedgerIssue]
    limitations: list[str] = LIMITATIONS
