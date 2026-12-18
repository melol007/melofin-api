"""Contrato da verificação de prontidão RTC."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

LIMITATIONS = [
    "Verifica somente as regras listadas em applied_rules; não é parecer nem atesta conformidade.",
    "Não calcula IBS, CBS ou IS e não julga alíquota, classificação ou crédito.",
    "A data de emissão pode não coincidir com a data do fato gerador; informe reference_date.",
]


class SourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    url: str
    act: str
    provision: str
    consulted_on: date


class RuleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    rule_id: str = Field(examples=["NFE-IBSCBS-GRUPO"])
    revision: int
    effective_from: date
    effective_to: date | None
    taxes: list[str]
    scope: str
    source: SourceOut

    @field_validator("taxes", mode="before")
    @classmethod
    def stable_order(cls, taxes: object) -> list[str]:
        # No catálogo é um conjunto, cuja ordem muda de um processo para outro.
        return sorted(taxes)


class AlertOut(BaseModel):
    code: Literal["required_field_missing", "scope_undetermined", "items_not_available"]
    severity: Literal["human_review_required"]
    items: list[int] = Field(description="Posições dos itens, a partir de 1")
    message: str
    rule: RuleOut


class RTCCheckResponse(BaseModel):
    catalog_version: str = Field(examples=["2026.12.18-1"])
    reference_date: date
    reference_date_source: Literal["informed", "issue_date"]
    model: str
    context: dict[str, str] = Field(description="Dados do XML usados para definir o alcance")
    item_count: int
    status: Literal["no_applicable_rules", "alerts", "no_alerts_from_applied_rules"]
    applied_rules: list[RuleOut]
    alerts: list[AlertOut]
    limitations: list[str] = LIMITATIONS
