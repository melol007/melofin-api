"""Alcance das regras publicadas no catálogo da RTC."""

from datetime import date
from pathlib import Path

import pytest

from app.modules.rtc.engine import DocumentFacts, evaluate, load_catalog

CATALOG = load_catalog(
    (Path(__file__).parents[1] / "app" / "rules" / "rtc" / "catalog.json").read_bytes()
)
NORMAL = {"crt": "3", "finNFe": "1", "idDest": "1"}


def run(context, on=date(2026, 9, 1), model="55", item=frozenset()):
    return evaluate(CATALOG, DocumentFacts(model, context, frozenset(), [item]), on)


@pytest.mark.parametrize("model", ["55", "65"])
def test_missing_group_asks_for_human_review(model):
    result = run(NORMAL, model=model)
    assert [(a.rule.rule_id, a.code, a.items) for a in result.alerts] == [
        ("NFE-IBSCBS-GRUPO", "required_field_missing", (1,))
    ]
    assert result.alerts[0].severity == "human_review_required"
    assert "implementação futura" in result.alerts[0].rule.message


def test_present_group_raises_no_alert():
    result = run(NORMAL, item={"imposto/IBSCBS"})
    assert result.status == "no_alerts_from_applied_rules"


@pytest.mark.parametrize("day", [date(2026, 8, 2), date(2027, 1, 1)])
def test_dates_outside_the_analysed_period(day):
    assert run(NORMAL, on=day).status == "no_applicable_rules"


@pytest.mark.parametrize(
    "change",
    [{"crt": "1"}, {"crt": "4"}, {"finNFe": "4"}, {"idDest": "3"}],
    ids=["simples", "mei", "return", "foreign"],
)
def test_out_of_scope_documents(change):
    assert run(NORMAL | change).status == "no_applicable_rules"


def test_unknown_tax_regime_is_not_assumed():
    context = {k: v for k, v in NORMAL.items() if k != "crt"}
    assert [a.code for a in run(context).alerts] == ["scope_undetermined"]
