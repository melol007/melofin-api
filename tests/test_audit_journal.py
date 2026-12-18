"""Audit Lens com lançamentos sintéticos."""

from datetime import date
from decimal import Decimal

import pytest

from app.modules.audit.journal import (
    AuditError,
    AuditParameters,
    Finding,
    analyze_journal,
    draw_sample,
)
from app.modules.reconciliation.csv_parser import CsvRow

MONDAY = date(2026, 3, 9)


def row(line, amount="10.00", day=MONDAY, **texts):
    return CsvRow(line, day, Decimal(amount), **texts)


def found(rows, code, **parameters):
    report = analyze_journal(rows, AuditParameters(**parameters))
    return [(f.lines, f.metric) for f in report.findings if f.code == code]


def test_total_keeps_every_cent():
    rows = [row(n, "0.10") for n in range(2, 12)] + [row(12, "-999999999999.99")]
    assert analyze_journal(rows).total_absolute == Decimal("1000000000000.99")


def test_exact_and_repeated_documents():
    rows = [
        row(2, document="NF 1", counterparty="Empresa X"),
        row(3, document="nf  1", counterparty="EMPRESA X"),
        row(4, document="NF 2", counterparty="Empresa X"),
        row(5, document="NF 2", counterparty="Empresa X", day=date(2026, 3, 16)),
    ]
    assert found(rows, "exact_duplicate") == [((2, 3), None)]
    assert found(rows, "repeated_document") == [((4, 5), None)]


def test_high_outlier_uses_median_and_mad():
    rows = [row(n, f"{90 + n}.00") for n in range(2, 22)] + [row(22, "-5000.00")]
    assert [lines for lines, _ in found(rows, "high_amount_outlier")] == [(22,)]


@pytest.mark.parametrize("rows", [[row(2)], [row(n) for n in range(2, 30)]], ids=["few", "flat"])
def test_outliers_are_not_evaluated_without_variation(rows):
    assert "high_amount_outlier" in analyze_journal(rows).not_evaluated


def test_weekend_and_round_amounts():
    rows = [row(2, "-3000.00", day=date(2026, 3, 14)), row(3, "3000.01"), row(4, "0.00")]
    assert found(rows, "weekend_entry") == [((2,), None)]
    assert found(rows, "round_amount") == [((2,), None)]


def test_concentration_reports_lines_not_names():
    rows = [row(2, "70.00", counterparty="Pessoa Fictícia"), row(3, "30.00", counterparty="Outra")]
    assert found(rows, "counterparty_concentration", concentration_threshold=Decimal("0.5")) == [
        ((2,), Decimal("0.7000"))
    ]
    assert "Pessoa" not in repr(analyze_journal(rows))
    assert "counterparty_concentration" in analyze_journal([row(2)]).not_evaluated


def test_benford_is_only_exploratory():
    assert analyze_journal([row(2)]).benford.status == "insufficient_data"
    result = analyze_journal([row(n, f"{n}.00") for n in range(100, 500)]).benford
    assert (result.status, result.rows) == ("exploratory_signal", 400)
    assert sum(result.observed) == 1
    assert result.expected[0] == Decimal("0.3010")


def test_sample_is_reproducible():
    rows = [row(n) for n in range(2, 102)]
    first = draw_sample(rows, seed=42, size=10)
    assert first == draw_sample(rows[::-1], seed=42, size=10)
    assert first != draw_sample(rows, seed=43, size=10)
    assert len(set(first)) == 10
    assert draw_sample(rows[:3], seed=1, size=10) == (2, 3, 4)


def test_sample_value_is_pinned():
    """Protege a reprodutibilidade entre versões: mudar o algoritmo quebra workpapers."""
    assert draw_sample([row(n) for n in range(2, 12)], seed=7, size=3) == (3, 4, 7)


def test_empty_journal():
    report = analyze_journal([])
    assert (report.findings, report.sample, report.total_absolute) == ((), (), 0)
    assert report.benford.status == "insufficient_data"
    assert Finding("weekend_entry", (1,)).metric is None


@pytest.mark.parametrize(
    "kwargs",
    [{"sample_size": 501}, {"round_multiple": Decimal(0)}, {"concentration_threshold": Decimal(2)}],
)
def test_invalid_parameters(kwargs):
    with pytest.raises(AuditError):
        AuditParameters(**kwargs)


def test_round_multiple_below_one_cent_is_invalid():
    with pytest.raises(AuditError):
        AuditParameters(round_multiple=Decimal("1E-30"))
