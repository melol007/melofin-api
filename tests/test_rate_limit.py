"""Limite de requisições: por cliente, global e janela de um minuto."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.rate_limit import (
    GLOBAL_LIMIT,
    PER_CLIENT_LIMIT,
    WINDOW_SECONDS,
    RateLimitMiddleware,
)
from app.main import create_app

URL = "/api/v1/rtc/check"  # sem arquivo responde 422, o que basta para contar
ORIGIN = "https://melofin.tech"


@pytest.fixture
def client():
    return TestClient(create_app(Settings(environment="test")))


def ip(address):
    return {"X-Forwarded-For": address, "Origin": ORIGIN}


def test_client_over_the_limit_gets_uniform_429(client):
    codes = {client.post(URL, headers=ip("203.0.113.1")).status_code for _ in range(PER_CLIENT_LIMIT)}
    assert codes == {422}

    response = client.post(URL, headers=ip("203.0.113.1"))
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "rate_limited"
    assert 1 <= int(response.headers["retry-after"]) <= WINDOW_SECONDS
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["access-control-allow-origin"] == ORIGIN

    assert client.post(URL, headers=ip("203.0.113.2")).status_code == 422


def test_get_and_preflight_are_never_limited(client):
    for _ in range(PER_CLIENT_LIMIT + 1):
        client.post(URL, headers=ip("203.0.113.1"))
    assert client.get("/healthz", headers=ip("203.0.113.1")).status_code == 200
    preflight = {**ip("203.0.113.1"), "Access-Control-Request-Method": "POST"}
    assert client.options(URL, headers=preflight).status_code == 200


def test_spoofed_addresses_do_not_pass_the_global_limit(client):
    codes = [
        client.post(URL, headers=ip(f"198.51.100.{n}")).status_code
        for n in range(GLOBAL_LIMIT + 5)
    ]
    assert codes.count(429) == 5


def test_window_frees_slots_and_blocked_requests_are_not_stored():
    now = [0.0]
    limiter = RateLimitMiddleware(FastAPI(), per_client=2, total=3, clock=lambda: now[0])
    assert [limiter._retry_after(key) for key in "aaab"] == [None, None, WINDOW_SECONDS, None]
    assert limiter._retry_after("c") == WINDOW_SECONDS
    assert len(limiter.accepted) == 3

    now[0] = WINDOW_SECONDS
    assert limiter._retry_after("a") is None
    assert len(limiter.accepted) == 1
