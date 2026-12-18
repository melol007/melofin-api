"""SAC e Price: valores conferidos à mão e propriedades que sempre valem."""

from decimal import Decimal as D

import pytest

from app.modules.pf.financing import FinancingError, build_schedule, monthly_rate

ONE_PERCENT = D("0.01")


def test_price_matches_the_textbook_payment():
    schedule = build_schedule("price", D("100000.00"), ONE_PERCENT, 12)
    assert {row.payment for row in schedule.rows[:-1]} == {D("8884.88")}
    assert D("8884.70") < schedule.rows[-1].payment <= D("8884.88")
    assert schedule.rows[0].interest == D("1000.00")


def test_sac_has_constant_amortization_and_known_interest():
    schedule = build_schedule("sac", D("120000.00"), ONE_PERCENT, 12)
    assert {row.amortization for row in schedule.rows} == {D("10000.00")}
    assert schedule.rows[0].payment == D("11200.00")
    assert schedule.rows[-1].payment == D("10100.00")
    assert schedule.total_interest == D("7800.00")


@pytest.mark.parametrize("system", ["sac", "price"])
@pytest.mark.parametrize(
    ("principal", "rate", "months"),
    [
        ("100.00", "0", 1),
        ("100.00", "0", 420),
        ("1000.00", "0", 3),
        ("1000.00", "1", 1),
        ("999999999.99", "0.0001", 420),
        ("240000.00", "0.00835516", 360),
        ("5000.00", "0.15", 48),
        ("333.33", "0.02", 7),
    ],
)
def test_schedule_always_closes_to_the_cent(system, principal, rate, months):
    principal, rate = D(principal), D(rate)
    schedule = build_schedule(system, principal, rate, months)
    assert schedule.rows[-1].balance == 0
    assert schedule.months <= months
    assert sum(row.amortization for row in schedule.rows) == principal
    assert schedule.total_paid == principal + schedule.total_interest
    for row in schedule.rows:
        assert row.payment == row.interest + row.amortization
        assert min(row.interest, row.amortization, row.balance) >= 0
        assert row.payment == row.payment.quantize(D("0.01"))


def test_zero_rate_puts_the_rounding_on_the_last_installment():
    schedule = build_schedule("price", D("1000.00"), D(0), 3)
    assert [row.payment for row in schedule.rows] == [D("333.34"), D("333.34"), D("333.32")]


@pytest.mark.parametrize("system", ["sac", "price"])
def test_extra_amortization_reduces_term_or_payment(system):
    args = (system, D("120000.00"), ONE_PERCENT, 120)
    baseline = build_schedule(*args)
    extras = {12: D("20000.00")}
    shorter = build_schedule(*args, extras, "reduce_term")
    lighter = build_schedule(*args, extras, "reduce_payment")

    assert shorter.months < baseline.months == lighter.months
    assert lighter.rows[12].payment < baseline.rows[12].payment
    assert shorter.total_interest < lighter.total_interest < baseline.total_interest
    for schedule in (shorter, lighter):
        assert schedule.total_extra == D("20000.00")
        assert schedule.rows[-1].balance == 0
        assert sum(r.amortization for r in schedule.rows) + schedule.total_extra == D("120000.00")


def test_extra_amortization_never_exceeds_the_balance():
    schedule = build_schedule("sac", D("1000.00"), ONE_PERCENT, 10, {2: D("5000.00")})
    assert (schedule.months, schedule.total_extra, schedule.rows[-1].balance) == (2, D("800.00"), 0)


def test_extra_on_the_last_month_has_nothing_to_pay():
    schedule = build_schedule("price", D("1000.00"), ONE_PERCENT, 5, {5: D("10.00")})
    assert (schedule.months, schedule.total_extra) == (5, 0)


def test_annual_rate_conversions():
    assert monthly_rate(D("1"), "monthly") == ONE_PERCENT
    assert monthly_rate(D("12"), "annual", "nominal") == ONE_PERCENT
    effective = monthly_rate(D("12"), "annual", "effective")
    assert effective.quantize(D("0.000000000001")) == D("0.009488792935")
    # 1e-25: a conferência roda na precisão padrão do Decimal (28 dígitos)
    assert abs((1 + effective) ** 12 - D("1.12")) < D("1e-25")


@pytest.mark.parametrize(
    ("system", "rate", "months", "code"),
    [
        ("price", "0.10", 420, "rate_term_out_of_range"),
        ("price", "0.01", 0, "term_out_of_range"),
        ("sac", "0.01", 421, "term_out_of_range"),
    ],
)
def test_out_of_range_inputs(system, rate, months, code):
    with pytest.raises(FinancingError, match=code):
        build_schedule(system, D("1000.00"), D(rate), months)


def test_sac_accepts_the_rate_and_term_that_price_refuses():
    schedule = build_schedule("sac", D("1000.00"), D("0.10"), 420)
    assert schedule.rows[-1].balance == 0
