"""Contrato da análise fiscal. Valores monetários saem como string decimal."""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

LIMITATIONS = [
    "Triagem técnica: não é parecer tributário nem comprova autorização do documento.",
    "XSD, assinatura digital e situação na SEFAZ não são verificados.",
    "A composição do vNF não é conferida; itens de serviço podem gerar falso positivo nas somas.",
]


class Issue(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str = Field(examples=["missing_field"])
    path: str = Field(examples=["ide/nNF"])


class FindingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str = Field(examples=["total_mismatch"])
    path: str = Field(examples=["total/ICMSTot/vProd"])
    severity: str = Field(examples=["human_review_required"])
    expected: Decimal | None = Field(default=None, examples=["0.30"])
    found: Decimal | None = Field(default=None, examples=["0.31"])
    documents: list[int] = Field(default=[], description="Posições dos documentos envolvidos")


class DocumentResult(BaseModel):
    index: int
    sha256: str
    status: Literal["parsed", "rejected"]
    error_code: str | None = None
    model: str | None = None
    series: str | None = None
    number: str | None = None
    masked_access_key: str | None = None
    issued_at: datetime | None = None
    environment: str | None = None
    has_protocol: bool | None = Field(
        default=None, description="Há protNFe no arquivo. Não comprova autorização."
    )
    item_count: int | None = None
    invoice_total: Decimal | None = None
    issues: list[Issue] = []
    findings: list[FindingOut] = []
    truncated: bool = Field(default=False, description="Listas cortadas no limite por documento")


class Summary(BaseModel):
    received: int
    parsed: int
    rejected: int
    issues: int = Field(description="Total antes de qualquer corte")
    findings: int = Field(description="Total antes de cortes, incluindo os do lote")


class NFeAnalysisResponse(BaseModel):
    rules_version: str = Field(description="Versão dos critérios usados nesta análise")
    summary: Summary
    documents: list[DocumentResult]
    batch_findings: list[FindingOut]
    xsd_validation: Literal["not_performed"] = "not_performed"
    signature_validation: Literal["not_performed"] = "not_performed"
    sefaz_authorization: Literal["not_checked"] = "not_checked"
    limitations: list[str] = LIMITATIONS
