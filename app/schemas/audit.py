"""Contrato do Audit Lens. Nomes, contas e textos do CSV não são devolvidos."""

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

LIMITATIONS = [
    "Sinais de triagem para revisão: não provam erro nem fraude.",
    "Feriados não são considerados; fim de semana é sábado e domingo.",
    "Em partida dobrada, débito e crédito podem aparecer como documento repetido.",
    "A amostra depende da numeração das linhas: guarde o file_sha256 junto com a seed.",
]


class _FromDomain(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class FindingOut(BaseModel):
    code: str = Field(examples=["high_amount_outlier"])
    lines: list[int] = Field(description="Linhas do CSV")
    line_count: int = Field(description="Total, mesmo que a lista tenha sido cortada")
    metric: Decimal | None = Field(
        default=None, description="Escore do atípico ou fração concentrada"
    )


class BenfordOut(_FromDomain):
    status: Literal["exploratory_signal", "insufficient_data"]
    rows: int
    observed: list[Decimal]
    expected: list[Decimal]
    mean_absolute_deviation: Decimal | None
    note: str = "Sinal exploratório; não é evidência de fraude."


class SampleEntry(_FromDomain):
    line: int
    date: date
    amount: Decimal


class RowIssueOut(_FromDomain):
    line: int
    code: str


class ParametersOut(_FromDomain):
    seed: int
    sample_size: int
    outlier_threshold: Decimal
    round_multiple: Decimal
    concentration_threshold: Decimal


class JournalAnalysisResponse(BaseModel):
    rules_version: str = Field(description="Versão dos critérios usados nesta análise")
    file_sha256: str
    rows_analyzed: int
    rows_rejected: int
    total_absolute: Decimal = Field(examples=["1234.56"])
    delimiter: str
    decimal_format: Literal["br", "en"]
    date_format: Literal["iso", "dmy", "mdy"]
    parameters: ParametersOut
    findings: list[FindingOut]
    finding_count: int
    not_evaluated: list[str]
    benford: BenfordOut
    sample: list[SampleEntry]
    row_issues: list[RowIssueOut]
    limitations: list[str] = LIMITATIONS
