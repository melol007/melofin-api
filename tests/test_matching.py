"""Matching com lançamentos sintéticos."""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.modules.reconciliation import matching
from app.modules.reconciliation.csv_parser import CsvRow
from app.modules.reconciliation.matching import Ambiguity, MatchingError, reconcile
from app.modules.reconciliation.ofx_parser import OfxTransaction

BASE = date(2026, 3, 10)


def bank(position, amount, day=0, memo=None, currency="BRL"):
    return OfxTransaction(
        position, 0, BASE + timedelta(day), Decimal(amount), currency, "DEBIT", memo=memo
    )


def row(line, amount, day=0, document=None):
    return CsvRow(line, BASE + timedelta(day), Decimal(amount), document=document)


def summary(result):
    return [(m.kind, m.basis, m.bank, m.ledger, str(m.difference)) for m in result.matches]


def test_same_day_is_preferred_over_window():
    result = reconcile([bank(1, "-10.00")], [row(2, "-10.00", day=2), row(3, "-10.00")])
    assert summary(result) == [("one_to_one", "same_day", (1,), (3,), "0.00")]
    assert result.unmatched_ledger == (2,)


@pytest.mark.parametrize(("day", "matched"), [(3, True), (4, False)])
def test_date_window(day, matched):
    result = reconcile([bank(1, "-10.00", day=day)], [row(2, "-10.00")])
    assert bool(result.matches) is matched


def test_one_cent_is_not_a_match():
    result = reconcile([bank(1, "-10.00")], [row(2, "-10.01")])
    assert (result.matches, result.unmatched_bank, result.unmatched_ledger) == ((), (1,), (2,))


def test_two_equal_candidates_are_ambiguous_not_chosen():
    result = reconcile([bank(1, "-10.00")], [row(2, "-10.00"), row(3, "-10.00")])
    assert result.matches == ()
    assert result.ambiguous == (
        Ambiguity("bank", 1, (2, 3)),
        Ambiguity("ledger", 2, (1,)),
        Ambiguity("ledger", 3, (1,)),
    )
    assert result.unmatched_bank == result.unmatched_ledger == ()
    assert result.duplicate_ledger == ((2, 3),)


def test_document_number_breaks_the_tie():
    result = reconcile(
        [bank(1, "-10.00", memo="PAG NF 000123")],
        [row(2, "-10.00", document="NF 999"), row(3, "-10.00", document="NF-123")],
    )
    assert summary(result) == [("one_to_one", "reference", (1,), (3,), "0.00")]


def test_reference_needs_the_whole_number():
    result = reconcile([bank(1, "-5.00", memo="NF 1234")], [row(2, "-10.00", document="123")])
    assert result.matches == ()


def test_partial_and_completed_installments():
    ledger = [row(2, "-100.00", document="500")]
    first = bank(1, "-30.00", memo="doc 500")
    partial = reconcile([first], ledger)
    assert summary(partial) == [("partial", "reference", (1,), (2,), "-70.00")]

    complete = reconcile([first, bank(2, "-70.00", day=30, memo="doc 500")], ledger)
    assert summary(complete) == [("grouped", "reference", (1, 2), (2,), "0.00")]


def test_one_payment_for_several_documents():
    result = reconcile(
        [bank(1, "-30.00", memo="NFs 501 e 502")],
        [row(2, "-10.00", document="501"), row(3, "-20.00", document="502")],
    )
    assert summary(result) == [("grouped", "reference", (1,), (2, 3), "0.00")]


@pytest.mark.parametrize(
    ("amount", "day", "kind"), [("-12.00", 0, "amount_divergence"), ("-10.00", 20, "date_divergence")]
)
def test_referenced_divergences(amount, day, kind):
    result = reconcile([bank(1, amount, day=day, memo="NF 700")], [row(2, "-10.00", document="700")])
    assert [m.kind for m in result.matches] == [kind]


def test_ledger_sign_must_be_stated():
    items, ledger = [bank(1, "-10.00")], [row(2, "10.00")]
    assert reconcile(items, ledger).matches == ()
    assert reconcile(items, ledger, ledger_sign="inverted").matches[0].difference == Decimal(0)


def test_result_does_not_depend_on_input_order():
    items = [bank(1, "-10.00"), bank(2, "-20.00", memo="NF 800"), bank(3, "-10.00", day=1)]
    ledger = [row(4, "-10.00"), row(5, "-20.00", document="800"), row(6, "-10.00", day=1)]
    assert reconcile(items, ledger) == reconcile(items[::-1], ledger[::-1])


def test_guards(monkeypatch):
    with pytest.raises(MatchingError, match="multiple_currencies"):
        reconcile([bank(1, "1"), bank(2, "1", currency="USD")], [])
    with pytest.raises(MatchingError, match="invalid_window"):
        reconcile([], [], window_days=31)
    monkeypatch.setattr(matching, "MAX_CANDIDATE_PAIRS", 3)
    with pytest.raises(MatchingError, match="too_many_candidates"):
        reconcile([bank(1, "1"), bank(2, "1")], [row(3, "1"), row(4, "1")])


@pytest.mark.parametrize("memo", ["NF 123/2", "pgto 123 / 02"])
def test_installment_number_picks_the_right_line(memo):
    ledger = [row(2, "-10.00", document="NF 123/1"), row(3, "-10.00", document="NF 123/2")]
    result = reconcile([bank(1, "-10.00", memo=memo)], ledger)
    assert summary(result) == [("one_to_one", "reference", (1,), (3,), "0.00")]


def test_document_without_installment_on_the_statement_keeps_both_open():
    ledger = [row(2, "-10.00", document="123/1"), row(3, "-10.00", document="123/2")]
    result = reconcile([bank(1, "-10.00", memo="NF 123")], ledger)
    assert result.matches == ()
    assert result.ambiguous[0] == Ambiguity("bank", 1, (2, 3))


def test_one_payment_settles_all_installments_of_a_document():
    ledger = [row(2, "-10.00", document="123/1"), row(3, "-10.00", document="123/2")]
    result = reconcile([bank(1, "-20.00", memo="NF 123")], ledger)
    assert summary(result) == [("grouped", "reference", (1,), (2, 3), "0.00")]


def test_partial_payment_of_an_installment():
    ledger = [row(2, "-10.00", document="123/1")]
    result = reconcile([bank(1, "-4.00", memo="NF 123/1")], ledger)
    assert summary(result) == [("partial", "reference", (1,), (2,), "-6.00")]


def test_year_and_sequence_are_not_read_as_installment():
    ledger = [row(2, "-10.00", document="2026/45")]
    result = reconcile([bank(1, "-4.00", memo="ano 2026")], ledger)
    assert result.matches == ()
