"""Planejador de metas: regras tributárias e valores conferidos à mão."""

from decimal import Decimal as D

import pytest

from app.modules.pf import goals

ONE_PERCENT = D("0.01")
CDB = goals.Product("cdb", ONE_PERCENT, taxed=True)
SAVINGS = goals.Product("poupanca", D("0.005"), taxed=False)
TREASURY = goals.Product("tesouro_selic", ONE_PERCENT, taxed=True, custody=True)


@pytest.mark.parametrize(
    ("days", "rate"),
    [(1, "0.225"), (180, "0.225"), (181, "0.2"), (360, "0.2"), (361, "0.175"),
     (720, "0.175"), (721, "0.15")],
)
def test_income_tax_brackets(days, rate):
    assert goals.income_tax_rate(days) == D(rate)


def test_iof_table_is_complete_and_ends_at_zero():
    table = goals.RULES["iof_percent_of_yield_by_day"]
    assert len(table) == 30
    assert table == sorted(table, reverse=True)
    assert [goals.iof_rate(day) for day in (1, 15, 29, 30, 365)] == [
        D("0.96"), D("0.5"), D("0.03"), D(0), D(0)
    ]


def test_savings_rule_changes_at_eight_and_a_half_percent():
    assert goals.savings_monthly_rate(D("8.51"), D(0)) == D("0.005")
    at_threshold = goals.savings_monthly_rate(D("8.5"), D(0))
    assert abs((1 + at_threshold) ** 12 - D("1.0595")) < D("1e-25")
    with_tr = goals.savings_monthly_rate(D("10"), D("0.1"))
    assert with_tr == D("0.006005")


def test_cdb_at_full_cdi_equals_the_annual_rate_over_twelve_months():
    monthly = goals.cdb_monthly_rate(D("12"), D("100"))
    assert abs((1 + monthly) ** 12 - D("1.12")) < D("1e-25")


def test_lump_sum_is_taxed_on_the_yield_only():
    outcome = goals.project(CDB, D("1000.00"), D(0), 12)
    assert outcome.gross_balance == D("1126.83")
    assert outcome.income_tax == D("22.19")  # 17,5% de 126,825 (365 dias)
    assert (outcome.iof, outcome.net_balance) == (0, D("1104.64"))


def test_each_contribution_has_its_own_age():
    outcome = goals.project(CDB, D(0), D("100.00"), 3)
    assert outcome.total_contributed == D("300.00")
    assert outcome.gross_balance == D("303.01")
    assert outcome.income_tax == D("0.68")  # 22,5% de (2,01 + 1,00 + 0)


def test_savings_is_not_taxed():
    outcome = goals.project(SAVINGS, D("1000.00"), D(0), 24)
    assert outcome.income_tax == outcome.iof == outcome.custody_fee == 0
    assert outcome.net_balance == outcome.gross_balance == D("1127.16")


def test_custody_only_above_the_exempt_amount():
    assert goals.project(TREASURY, D("9000.00"), D(0), 6).custody_fee == 0
    zero_rate = goals.Product("tesouro_selic", D(0), taxed=True, custody=True)
    assert goals.project(zero_rate, D("22000.00"), D(0), 12).custody_fee == D("24.00")


@pytest.mark.parametrize("product", [CDB, SAVINGS, TREASURY])
def test_required_contribution_is_the_smallest_that_reaches_the_target(product):
    args = (D("5000.00"), D("30000.00"), 36)
    contribution = goals.required_contribution(product, *args)
    initial, target, months = args
    assert goals.project(product, initial, contribution, months).net_balance >= target
    less = contribution - D("0.01")
    assert goals.project(product, initial, less, months).net_balance < target


def test_no_contribution_needed_when_the_initial_amount_is_enough():
    assert goals.required_contribution(CDB, D("1000.00"), D("500.00"), 12) == 0


def test_months_to_target():
    flat = goals.Product("poupanca", D(0), taxed=False)
    assert goals.months_to_target(flat, D(0), D("100.00"), D("1000.00")) == 10
    assert goals.months_to_target(flat, D("1000.00"), D(0), D("1000.00")) == 0
    assert goals.months_to_target(flat, D(0), D(0), D("1.00")) is None
    months = goals.months_to_target(CDB, D(0), D("100.00"), D("1000.00"))
    assert goals.project(CDB, D(0), D("100.00"), months).net_balance >= D("1000.00")
    assert goals.project(CDB, D(0), D("100.00"), months - 1).net_balance < D("1000.00")


def test_extreme_horizon_and_values_stay_exact():
    extreme = goals.Product("cdb", goals.annual_to_monthly(D(100)), taxed=True)
    outcome = goals.project(extreme, D("1000000000"), D("1000000000"), 600)
    assert outcome.net_balance > outcome.total_contributed
