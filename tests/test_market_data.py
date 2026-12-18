"""Moedas, indicadores e ações, sem acesso à rede."""

import json
from datetime import UTC, date, datetime
from email.message import Message
from urllib.error import HTTPError

import pytest
from fastapi.testclient import TestClient

from app.api import market_data
from app.core.config import Settings
from app.main import create_app
from app.modules.market import feed as feed_module
from app.modules.market import providers
from app.modules.market.feed import Feed, Fetched, http_get
from app.modules.market.quotes import SourceError

TODAY = date(2026, 12, 18)
NOW = datetime(2026, 12, 18, 17, 0, tzinfo=UTC)


def rates(*codes: str) -> bytes:
    item = {"codein": "BRL", "bid": "5.6599", "ask": "5.6604", "pctChange": "-0.17",
            "timestamp": "1797624197"}
    return json.dumps({f"{code}BRL": item for code in codes}).encode()


def series(value: str = "13.75", when: str = "18/12/2026") -> bytes:
    return json.dumps([{"data": "01/12/2026", "valor": "1"},
                       {"data": when, "valor": value}]).encode()


def stock(url: str, headers: dict) -> bytes:
    symbol = url.rsplit("=", 1)[1]
    return (f'{{"results":[{{"symbol":"{symbol}","data":{{"currency":"BRL",'
            '"regularMarketPrice":30.5}}]}').encode()


class Clock:
    def __init__(self) -> None:
        self.value = 0.0

    def __call__(self) -> float:
        return self.value


def make_feed(keys, fetch, clock=None, ttl=600, max_stale=3600) -> Feed:
    return Feed(keys, fetch, ttl=ttl, max_stale=max_stale, clock=clock or Clock(), now=lambda: NOW)


def client_with(dependency, feed) -> TestClient:
    app = create_app(Settings(environment="test"))
    app.dependency_overrides[dependency] = lambda: feed
    return TestClient(app)


def test_currencies_are_labelled_delayed_with_their_times():
    fetch = providers.currencies_fetcher(None, lambda url, headers: rates("USD", "BTC"))
    feed = make_feed(tuple(providers.CURRENCIES), fetch)
    body = client_with(market_data.get_currency_feed, feed).get("/api/v1/market/currencies").json()
    usd, eur = body["items"][0], body["items"][1]
    assert (usd["status"], usd["bid"], usd["kind"]) == ("delayed", "5.6599", "currency")
    assert usd["provider_time"].startswith("2026-12-18")
    assert usd["fetched_at"].startswith("2026-12-18T17:00:00")
    assert usd["age_seconds"] == 0
    assert (eur["status"], eur["bid"]) == ("unavailable", None)
    assert body["failure"] == "invalid_response"  # veio só parte


def test_indicators_ask_daily_series_only_up_to_today():
    urls = []

    def get(url):
        urls.append(url)
        return series()

    providers.indicators_fetcher(get, lambda: TODAY)()
    assert "bcdata.sgs.432/" in urls[0] and "dataFinal=18/12/2026" in urls[0]
    assert urls[2].endswith("433/dados/ultimos/1?formato=json")


def test_indicators_keep_what_arrived_and_say_what_failed():
    def get(url):
        if "sgs.4389/" in url:
            raise SourceError("source_unavailable")
        return series()

    feed = make_feed(tuple(providers.SERIES), providers.indicators_fetcher(get, lambda: TODAY))
    body = client_with(market_data.get_indicator_feed, feed).get("/api/v1/market/indicators").json()
    found = {item["id"]: item for item in body["items"]}
    selic = found["selic_target"]
    assert (selic["value"], selic["status"]) == ("13.75", "published")
    assert selic["reference_date"] == "2026-12-18"
    assert found["cdi"]["status"] == "unavailable"
    assert body["failure"] == "source_unavailable"


def test_indicator_source_down_is_not_hammered():
    calls = []

    def get(url):
        calls.append(url)
        raise SourceError("source_unavailable")

    fetched = providers.indicators_fetcher(get, lambda: TODAY)()
    assert (len(calls), fetched.values) == (2, {})


def test_cache_then_stale_then_unavailable():
    clock, calls = Clock(), []

    def fetch():
        calls.append(1)
        if len(calls) > 1:
            raise SourceError("source_unavailable")
        return Fetched({"a": 1})

    feed = make_feed(("a",), fetch, clock)
    assert feed.snapshot()[0][0].stale is False
    clock.value = 599
    feed.snapshot()
    assert len(calls) == 1
    clock.value = 600
    (item,), failure = feed.snapshot()
    assert (item.value, item.stale, failure) == (1, True, "source_unavailable")
    clock.value = 3600
    assert feed.snapshot()[0][0].value is None


def test_stocks_without_token_query_only_the_free_ones():
    calls = []

    def get(url, headers):
        calls.append((url, headers))
        return stock(url, headers)

    feed = make_feed(providers.SANDBOX_STOCKS, providers.stocks_fetcher(None, get))
    body = client_with(market_data.get_stock_feed, feed).get("/api/v1/market/stocks").json()
    assert len(calls) == 4 and calls[0][1] == {}
    assert body["token_configured"] is False and body["failure"] is None
    found = {item["symbol"]: item["status"] for item in body["items"]}
    assert (found["PETR4"], found["WEGE3"]) == ("delayed", "unavailable")


def test_stocks_token_goes_only_in_the_header():
    calls = []

    def get(url, headers):
        calls.append((url, headers))
        return stock(url, headers)

    feed = make_feed(providers.STOCKS, providers.stocks_fetcher("segredo-ficticio", get))
    response = client_with(market_data.get_stock_feed, feed).get("/api/v1/market/stocks")
    assert len(calls) == len(providers.STOCKS)
    assert calls[0][1] == {"Authorization": "Bearer segredo-ficticio"}
    assert all("segredo" not in url for url, _ in calls)
    assert "segredo" not in response.text and response.json()["token_configured"] is True


@pytest.mark.parametrize(
    ("parse", "data"),
    [
        (providers.parse_currencies, b"<html>"),
        (providers.parse_currencies, b"{}"),
        (providers.parse_currencies, b"[]"),
        (providers.parse_series, b"[]"),
        (providers.parse_series, b'[{"data":"x","valor":"1"}]'),
        (providers.parse_series, b'[{"data":"01/12/2026","valor":"NaN"}]'),
    ],
)
def test_unusable_responses_are_rejected(parse, data):
    with pytest.raises(SourceError, match="invalid_response"):
        parse(data)


@pytest.mark.parametrize(
    ("code", "attempts", "reason"),
    [(500, 2, "source_unavailable"), (404, 1, "source_unavailable"), (429, 1, "rate_limited")],
)
def test_only_server_errors_are_retried_once(monkeypatch, code, attempts, reason):
    calls = []

    def fail(request, timeout):
        calls.append(timeout)
        raise HTTPError("u", code, "x", Message(), None)

    monkeypatch.setattr(feed_module, "urlopen", fail)
    with pytest.raises(SourceError, match=reason):
        http_get("https://exemplo.test")
    assert calls == [feed_module.TIMEOUT_SECONDS] * attempts


@pytest.mark.parametrize(
    ("path", "setting"),
    [("currencies", "fx_feed_enabled"), ("indicators", "indicators_feed_enabled"),
     ("stocks", "market_feed_enabled")],
)
def test_disabled_feed_returns_the_documented_demo_without_network(monkeypatch, path, setting):
    monkeypatch.setattr(feed_module, "urlopen", None)
    client = TestClient(create_app(Settings(environment="test", **{setting: False})))
    response = client.get(f"/api/v1/market/{path}")
    assert response.status_code == 200 and response.json()["mode"] == "demonstration"
    assert {item["status"] for item in response.json()["items"]} == {"demo"}
    operation = client.get("/openapi.json").json()["paths"][f"/api/v1/market/{path}"]["get"]
    example = operation["responses"]["200"]["content"]["application/json"]["example"]
    assert example["mode"] == "demonstration"


def test_tokens_are_not_printed_with_the_settings():
    settings = Settings(environment="test", brapi_token="segredo-ficticio")
    assert "segredo" not in repr(settings)
