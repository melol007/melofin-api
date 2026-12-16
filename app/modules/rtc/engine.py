"""Catálogo versionado e motor de alertas da RTC (IBS/CBS/IS).

O motor não conhece regra fiscal: tudo vem do catálogo, com fonte oficial e vigência.
Ele não calcula tributo e nunca conclui que um documento está em conformidade.
"""

from collections.abc import Mapping, Sequence, Set
from dataclasses import dataclass
from datetime import date
from itertools import combinations
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

DocumentModel = Literal["55", "65", "57", "nfse"]
Tax = Literal["IBS", "CBS", "IS"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Source(_Strict):
    url: str
    act: str = Field(min_length=1)  # ex.: número e data do ato
    provision: str = Field(min_length=1)  # artigo, cláusula ou item
    consulted_on: date

    @field_validator("url")
    @classmethod
    def official_https_url(cls, url: str) -> str:
        parts = urlsplit(url)
        if parts.scheme != "https" or not (parts.hostname or "").endswith(".gov.br"):
            raise ValueError("a fonte deve ser uma URL https de domínio .gov.br")
        return url


class Rule(_Strict):
    rule_id: str = Field(pattern=r"^[A-Z0-9-]+$")
    revision: int = Field(ge=1)
    source: Source
    effective_from: date
    effective_to: date | None = None  # inclusive
    models: frozenset[DocumentModel] = Field(min_length=1)
    taxes: frozenset[Tax] = Field(min_length=1)
    scope: str = Field(min_length=1)  # descrição humana do alcance
    # fato de contexto -> valores em que a regra se aplica
    applies_when: dict[str, frozenset[str]] = {}
    level: Literal["document", "item"]
    required_field: str = Field(min_length=1)
    message: str = Field(min_length=1)

    @model_validator(mode="after")
    def valid_period(self) -> Self:
        if self.effective_to is not None and self.effective_to < self.effective_from:
            raise ValueError("effective_to anterior a effective_from")
        return self

    def in_force(self, on: date) -> bool:
        return self.effective_from <= on and (self.effective_to is None or on <= self.effective_to)


class Catalog(_Strict):
    catalog_version: str = Field(min_length=1)
    rules: tuple[Rule, ...] = ()

    @model_validator(mode="after")
    def revisions_do_not_overlap(self) -> Self:
        for first, second in combinations(self.rules, 2):
            if first.rule_id != second.rule_id:
                continue
            if first.revision == second.revision or (
                first.effective_from <= (second.effective_to or date.max)
                and second.effective_from <= (first.effective_to or date.max)
            ):
                raise ValueError(f"revisões conflitantes da regra {first.rule_id}")
        return self


@dataclass(frozen=True)
class DocumentFacts:
    model: DocumentModel
    context: Mapping[str, str]
    document_fields: Set[str]  # campos preenchidos no nível do documento
    item_fields: Sequence[Set[str]]  # um conjunto por item


@dataclass(frozen=True)
class Alert:
    rule: Rule
    code: Literal["required_field_missing", "scope_undetermined", "items_not_available"]
    items: tuple[int, ...] = ()  # posições a partir de 1
    severity: Literal["human_review_required"] = "human_review_required"


@dataclass(frozen=True)
class Evaluation:
    catalog_version: str
    reference_date: date
    status: Literal["no_applicable_rules", "alerts", "no_alerts_from_applied_rules"]
    applied_rules: tuple[Rule, ...]
    alerts: tuple[Alert, ...]


def load_catalog(data: bytes) -> Catalog:
    return Catalog.model_validate_json(data)


def evaluate(catalog: Catalog, facts: DocumentFacts, reference_date: date) -> Evaluation:
    applied: list[Rule] = []
    alerts: list[Alert] = []

    for rule in catalog.rules:
        if facts.model not in rule.models or not rule.in_force(reference_date):
            continue
        # Fato conhecido e fora do alcance exclui a regra; fato ausente exige revisão.
        if any(
            name in facts.context and facts.context[name] not in allowed
            for name, allowed in rule.applies_when.items()
        ):
            continue
        if any(name not in facts.context for name in rule.applies_when):
            alerts.append(Alert(rule, "scope_undetermined"))
            continue

        if rule.level == "document":
            applied.append(rule)
            if rule.required_field not in facts.document_fields:
                alerts.append(Alert(rule, "required_field_missing"))
        elif not facts.item_fields:
            alerts.append(Alert(rule, "items_not_available"))
        else:
            applied.append(rule)
            missing = tuple(
                position
                for position, fields in enumerate(facts.item_fields, start=1)
                if rule.required_field not in fields
            )
            if missing:
                alerts.append(Alert(rule, "required_field_missing", missing))

    if alerts:
        status = "alerts"
    else:
        status = "no_alerts_from_applied_rules" if applied else "no_applicable_rules"
    return Evaluation(
        catalog.catalog_version, reference_date, status, tuple(applied), tuple(alerts)
    )
