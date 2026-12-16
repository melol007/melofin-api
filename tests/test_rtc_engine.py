"""Motor RTC com regras FICTÍCIAS: não representam nenhuma norma real."""

import json
from datetime import date

import pytest
from pydantic import ValidationError

from app.modules.rtc.engine import DocumentFacts, evaluate, load_catalog


def rule(**changes):
    base = {
        "rule_id": "FICTICIA-001",
        "revision": 1,
        "source": {
            "url": "https://exemplo.gov.br/ato-ficticio",
            "act": "Ato fictício",
            "provision": "art. 0",
            "consulted_on": "2026-12-16",
        },
        "effective_from": "2030-01-01",
        "effective_to": "2030-12-31",
        "models": ["55"],
        "taxes": ["IBS"],
        "scope": "Somente para testes",
        "level": "item",
        "required_field": "campo_ficticio",
        "message": "Campo fictício ausente",
    }
    return base | changes


def catalog(*rules):
    return load_catalog(json.dumps({"catalog_version": "teste", "rules": rules}).encode())


def facts(model="55", context=None, items=({"campo_ficticio"}, set()), document=frozenset()):
    return DocumentFacts(model, context or {}, document, items)


def test_missing_item_field_is_reported_by_position():
    result = evaluate(catalog(rule()), facts(), date(2030, 6, 1))
    assert [(a.code, a.items, a.severity) for a in result.alerts] == [
        ("required_field_missing", (2,), "human_review_required")
    ]
    assert result.alerts[0].rule.source.provision == "art. 0"
    assert result.status == "alerts"


@pytest.mark.parametrize(
    ("day", "applies"),
    [("2029-12-31", False), ("2030-01-01", True), ("2030-12-31", True), ("2031-01-01", False)],
)
def test_effective_period_is_inclusive(day, applies):
    result = evaluate(catalog(rule()), facts(), date.fromisoformat(day))
    assert bool(result.alerts) is applies


def test_nothing_applicable_is_not_compliance():
    result = evaluate(catalog(rule()), facts(model="65"), date(2030, 6, 1))
    assert (result.status, result.applied_rules) == ("no_applicable_rules", ())


def test_complete_document_only_says_no_alerts():
    result = evaluate(catalog(rule()), facts(items=({"campo_ficticio"},)), date(2030, 6, 1))
    assert result.status == "no_alerts_from_applied_rules"


@pytest.mark.parametrize(
    ("context", "codes"),
    [
        ({}, ["scope_undetermined"]),
        ({"regime": "outro"}, []),
        ({"regime": "a"}, ["required_field_missing"]),
    ],
)
def test_scope(context, codes):
    rules = catalog(rule(applies_when={"regime": ["a"]}))
    result = evaluate(rules, facts(context=context), date(2030, 6, 1))
    assert [a.code for a in result.alerts] == codes


def test_document_level_and_missing_items():
    document_rule = catalog(rule(level="document"))
    ok = evaluate(document_rule, facts(document={"campo_ficticio"}), date(2030, 6, 1))
    assert ok.alerts == ()

    no_items = evaluate(catalog(rule()), facts(items=()), date(2030, 6, 1))
    assert [a.code for a in no_items.alerts] == ["items_not_available"]


def test_consecutive_revisions_are_selected_by_date():
    rules = catalog(
        rule(), rule(revision=2, effective_from="2031-01-01", effective_to=None)
    )
    assert evaluate(rules, facts(), date(2031, 1, 1)).alerts[0].rule.revision == 2


@pytest.mark.parametrize(
    "rules",
    [
        [rule(), rule(revision=2, effective_from="2030-06-01", effective_to=None)],
        [rule(), rule(effective_from="2031-01-01", effective_to=None)],
        [rule(effective_to="2029-01-01")],
        [rule(source=rule()["source"] | {"url": "https://blog.example.com/x"})],
        [rule(source=rule()["source"] | {"url": "https://evilgov.br/x"})],
        [rule(campo_desconhecido=1)],
    ],
    ids=["overlap", "same-revision", "period", "unofficial", "lookalike", "extra"],
)
def test_invalid_catalog_is_rejected(rules):
    with pytest.raises(ValidationError):
        catalog(*rules)
