"""Integração de GET /api/v1/market/quotes, sem acesso à rede."""

import pytest
from fastapi.testclient import TestClient

from app.api.market import get_quote_service
from app.core.config import Settings
from app.main import create_app
from app.modules.market.quotes import TICKERS, QuoteService, SourceError
from tests.test_quotes import body

URL = "/api/v1/market/quotes"


def make_client(fetch, **settings):
    app = create_app(Settings(environment="test", **settings))
    service = QuoteService(fetch)
    app.dependency_overrides[get_quote_service] = lambda: service
    return TestClient(app)


def forbidden():
    raise AssertionError("a fonte externa não deveria ser consultada")


def test_live_feed():
    response = make_client(body, market_feed_enabled=True).get(URL, params={"symbols": "AAPL"})
    assert response.status_code == 200
    data = response.json()
    assert (data["mode"], data["source"], data["failure"]) == ("live_feed", "brapi.dev", None)
    assert [q["symbol"] for q in data["quotes"]] == list(TICKERS)  # parâmetro ignorado
    assert data["quotes"][0]["price"] == "39.04"
    assert data["cache_seconds"] == 4 * 60 * 60


@pytest.mark.parametrize("reason", ["rate_limited", "source_unavailable"])
def test_source_failure_is_explicit_and_not_an_http_error(reason):
    def fail():
        raise SourceError(reason)

    response = make_client(fail, market_feed_enabled=True).get(URL)
    assert response.status_code == 200
    data = response.json()
    assert data["failure"] == reason
    assert {(q["status"], q["price"]) for q in data["quotes"]} == {("unavailable", None)}


def test_disabled_feed_never_calls_the_source():
    data = make_client(forbidden, market_feed_enabled=False).get(URL).json()
    assert (data["mode"], data["source"], data["cache_seconds"]) == ("demonstration", None, 0)
    assert {q["status"] for q in data["quotes"]} == {"demo"}
    assert [q["price"] for q in data["quotes"]] == ["10.00", "20.00", "30.00", "40.00"]
    assert "fictícios" in data["notice"]


def test_flag_defaults_on_and_is_read_from_environment(monkeypatch):
    monkeypatch.delenv("MELOFIN_MARKET_FEED_ENABLED", raising=False)
    assert Settings().market_feed_enabled is True
    monkeypatch.setenv("MELOFIN_MARKET_FEED_ENABLED", "false")
    assert Settings().market_feed_enabled is False


def test_route_is_documented():
    client = make_client(forbidden)
    assert "get" in client.get("/openapi.json").json()["paths"][URL]
