"""Cache e fallback das cotações, sem acesso à rede."""

import json
from decimal import Decimal
from email.message import Message
from urllib.error import HTTPError

import pytest

from app.modules.market import quotes
from app.modules.market.quotes import (
    CACHE_SECONDS,
    MAX_STALE_SECONDS,
    RETRY_SECONDS,
    TICKERS,
    QuoteService,
    SourceError,
    fetch_brapi,
    parse_brapi,
)


def body(symbols=TICKERS, price="39.04", currency="BRL") -> bytes:
    items = ",".join(
        f'{{"symbol":"{s}","data":{{"currency":"{currency}","regularMarketPrice":{price},'
        '"regularMarketChangePercent":-1.29,"regularMarketTime":"2026-12-15T21:00:00.000Z"}}'
        for s in symbols
    )
    return f'{{"results":[{items}]}}'.encode()


class Source:
    """Devolve as respostas em ordem; a última se repete."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = 0
        self.now = 1000.0

    def fetch(self):
        self.calls += 1
        response = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(response, Exception):
            raise response
        return response

    def service(self):
        return QuoteService(self.fetch, lambda: self.now)


def statuses(snapshot):
    return [q.status for q in snapshot.quotes]


def test_parses_prices_as_decimal():
    price = parse_brapi(body(price="0.10"))["PETR4"]
    assert price.price == Decimal("0.10") and str(price.change_percent) == "-1.29"
    assert price.market_time.utcoffset().total_seconds() == 0


@pytest.mark.parametrize(
    "data",
    [b"<html>", b"[]", b"{}", b'{"results":[1]}', b"[" * 100_000, body(currency="USD"),
     body(price="null"), body(price="NaN"), body(price="-1"), body(symbols=("AAPL",))],
    ids=["html", "list", "empty", "shape", "nested", "currency", "null", "nan", "neg", "other"],
)  # fmt: skip
def test_rejects_unusable_responses(data):
    with pytest.raises(SourceError, match="invalid_response"):
        parse_brapi(data)


def test_cache_lasts_four_hours():
    source = Source(body())
    service = source.service()
    service.snapshot()
    source.now += CACHE_SECONDS - 1
    assert statuses(service.snapshot()) == ["delayed"] * 4
    assert source.calls == 1
    source.now += 1
    service.snapshot()
    assert source.calls == 2


def test_failure_serves_marked_old_value_then_nothing():
    source = Source(body(), SourceError("source_unavailable"))
    service = source.service()
    service.snapshot()
    source.now += CACHE_SECONDS
    stale = service.snapshot()
    assert statuses(stale) == ["stale"] * 4 and stale.failure == "source_unavailable"
    assert stale.quotes[0].age_seconds == CACHE_SECONDS
    source.now += MAX_STALE_SECONDS
    expired = service.snapshot()
    assert statuses(expired) == ["unavailable"] * 4 and expired.quotes[0].price is None


@pytest.mark.parametrize(("retry_after", "wait"), [(0, RETRY_SECONDS), (900, 900)])
def test_failure_is_not_retried_immediately(retry_after, wait):
    source = Source(SourceError("rate_limited", retry_after), body())
    service = source.service()
    assert statuses(service.snapshot()) == ["unavailable"] * 4
    source.now += wait - 1
    assert service.snapshot().failure == "rate_limited" and source.calls == 1
    source.now += 1
    assert statuses(service.snapshot()) == ["delayed"] * 4


def test_partial_response_is_explicit_and_retried_sooner():
    source = Source(body(symbols=TICKERS[:1]), body())
    service = source.service()
    assert statuses(service.snapshot()) == ["delayed"] + ["unavailable"] * 3
    source.now += RETRY_SECONDS
    assert statuses(service.snapshot()) == ["delayed"] * 4


@pytest.mark.parametrize(
    ("error", "reason", "retry_after"),
    [
        (TimeoutError(), "source_unavailable", 0),
        (HTTPError("u", 500, "x", Message(), None), "source_unavailable", 0),
        (HTTPError("u", 429, "x", {"Retry-After": "60"}, None), "rate_limited", 60),
    ],
    ids=["timeout", "500", "429"],
)
def test_network_errors_become_source_errors(monkeypatch, error, reason, retry_after):
    def fail(request, timeout):
        assert timeout == quotes.TIMEOUT_SECONDS
        raise error

    monkeypatch.setattr(quotes, "urlopen", fail)
    with pytest.raises(SourceError) as caught:
        fetch_brapi()
    assert (caught.value.reason, caught.value.retry_after) == (reason, retry_after)


def test_fixture_is_valid_json():
    assert len(json.loads(body())["results"]) == 4
