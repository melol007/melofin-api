"""Integração de POST /api/v1/pf/financiamento."""

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.api.examples import JSON_REQUESTS, RESPONSES
from app.core.config import Settings
from app.main import create_app

URL = "/api/v1/pf/financiamento"
BASE = JSON_REQUESTS["financing"]


@pytest.fixture
def client():
    return TestClient(create_app(Settings(environment="test")))


def post(client, **changes):
    return client.post(URL, json={**BASE, **changes})


def test_documented_example_is_the_real_response(client):
    response = post(client)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == RESPONSES["financing"]


def test_income_commitment_is_optional_and_labelled_as_estimate(client):
    body = post(client).json()
    commitment = body["results"][0]["income_commitment"]
    assert commitment["first_payment_percent"] == "8.24"
    assert "não é aprovação" in commitment["note"]
    assert post(client, monthly_income=None).json()["results"][0]["income_commitment"] is None


def test_extra_amortization_reports_the_hypothesis_and_the_savings(client):
    body = post(
        client,
        term_months=120,
        asset_value="120000.00",
        down_payment="0",
        system="sac",
        extra_amortizations=[{"month": 12, "amount": "20000.00"}],
    ).json()
    (result,) = body["results"]
    assert result["extra_effect"]["months_saved"] == 20
    assert result["extra_effect"]["interest_saved"] != "0.00"
    assert any("reduz o prazo" in text for text in body["assumptions"])


def test_annual_rate_is_converted_and_stated(client):
    body = post(client, rate_percent="12", rate_period="annual").json()
    assert body["monthly_rate_percent"] == "0.94887929"
    assert any("efetiva" in text for text in body["assumptions"])


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"asset_value": "0"}, "validation_error"),
        ({"asset_value": "-1"}, "validation_error"),
        ({"asset_value": "1e30"}, "validation_error"),
        ({"asset_value": "1500.001"}, "validation_error"),
        ({"asset_value": "NaN"}, "validation_error"),
        ({"down_payment": "-1"}, "validation_error"),
        ({"rate_percent": "-0.1"}, "validation_error"),
        ({"term_months": 0}, "validation_error"),
        ({"term_months": 421}, "validation_error"),
        ({"monthly_income": "0"}, "validation_error"),
        ({"installment": "10.00"}, "validation_error"),
        ({"down_payment": "1500.00"}, "down_payment_too_high"),
        ({"down_payment": "1400.01"}, "financed_amount_too_small"),
        ({"rate_percent": "101"}, "monthly_rate_out_of_range"),
        ({"rate_percent": "10", "term_months": 420}, "rate_term_out_of_range"),
        ({"extra_amortizations": [{"month": 4, "amount": "1"}]}, "extra_month_out_of_range"),
        ({"extra_amortizations": [{"month": 1, "amount": "0"}]}, "validation_error"),
        (
            {"extra_amortizations": [{"month": 1, "amount": "1"}, {"month": 1, "amount": "2"}]},
            "duplicated_extra_month",
        ),
    ],
)
def test_invalid_requests_use_the_envelope(client, changes, code):
    response = post(client, **changes)
    assert (response.status_code, response.json()["error"]["code"]) == (422, code)


def test_malformed_json_is_a_validation_error(client):
    response = client.post(URL, content=b"{", headers={"Content-Type": "application/json"})
    assert (response.status_code, response.json()["error"]["code"]) == (422, "validation_error")


def test_route_is_documented(client):
    operation = client.get("/openapi.json").json()["paths"][URL]["post"]
    assert {"200", "413", "422", "429", "500"} <= set(operation["responses"])


GOALS_URL = "/api/v1/pf/metas"
GOAL = JSON_REQUESTS["goals"]


def plan(client, **changes):
    body = {key: value for key, value in {**GOAL, **changes}.items() if value is not None}
    return client.post(GOALS_URL, json=body)


def test_goal_example_is_the_real_response(client):
    response = plan(client)
    assert response.status_code == 200
    assert response.json() == RESPONSES["goals"]


def test_goal_solves_the_missing_value(client):
    body = plan(client, monthly_contribution=None).json()
    assert body["solved_for"] == "monthly_contribution"
    assert all(item["target_reached"] for item in body["scenarios"])
    body = plan(client, months=None).json()
    assert body["solved_for"] == "months"
    assert all(item["months"] > 0 for item in body["scenarios"])


def test_goal_out_of_reach_has_no_balance(client):
    body = plan(client, months=None, monthly_contribution="0", initial_amount="0").json()
    for item in body["scenarios"]:
        assert (item["target_reached"], item["months"], item["net_balance"]) == (False, None, None)


def test_goal_without_target_is_a_projection(client):
    scenarios = plan(client, target_amount=None).json()["scenarios"]
    assert [item["product"] for item in scenarios] == ["poupanca", "cdb", "tesouro_selic"]
    assert {item["target_reached"] for item in scenarios} == {None}


def test_goal_only_computes_scenarios_with_their_rates(client):
    body = plan(client, rates={"selic_annual_percent": "10"}).json()
    assert [item["product"] for item in body["scenarios"]] == ["tesouro_selic"]


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"rates": {}}, "no_scenario"),
        ({"rates": {"cdi_annual_percent": "10"}}, "no_scenario"),
        ({"rates": {"selic_annual_percent": "-1"}}, "validation_error"),
        ({"rates": {"selic_annual_percent": "101"}}, "validation_error"),
        ({"months": 601}, "validation_error"),
        ({"months": 0}, "validation_error"),
        ({"target_amount": "0"}, "validation_error"),
        ({"monthly_contribution": "-1"}, "validation_error"),
        ({"months": None, "target_amount": None}, "validation_error"),
    ],
)
def test_goal_invalid_requests(client, changes, code):
    response = plan(client, **changes)
    assert (response.status_code, response.json()["error"]["code"]) == (422, code)


def test_minimum_income_and_amortization_impact(client):
    body = {
        "asset_value": "50000.00", "down_payment": "10000.00", "rate_percent": "1",
        "rate_period": "monthly", "term_months": 48, "system": "price", "asset_type": "auto",
    }  # fmt: skip
    plain = client.post("/api/v1/pf/financiamento", json=body).json()
    result = plain["results"][0]
    highest = Decimal(result["summary"]["highest_payment"])
    income = Decimal(result["recommended_minimum_income"])
    assert plain["asset_type"] == "auto"
    assert income * Decimal("0.30") >= highest > (income - Decimal("0.01")) * Decimal("0.30")
    assert result["amortization_impact"] is None

    body["extra_amortizations"] = [{"month": 6, "amount": "5000.00"}]
    term = client.post("/api/v1/pf/financiamento", json=body).json()["results"][0]
    assert term["amortization_impact"]["months_reduced"] > 0
    assert term["amortization_impact"]["payment_reduction"] == "0.00"

    body["extra_strategy"] = "reduce_payment"
    lower = client.post("/api/v1/pf/financiamento", json=body).json()["results"][0]
    impact = lower["amortization_impact"]
    assert (impact["months_reduced"], impact["reference_month"]) == (0, 7)
    assert Decimal(impact["payment_reduction"]) > 0
