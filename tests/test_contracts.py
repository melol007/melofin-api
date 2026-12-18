"""O que o OpenAPI promete é o que a API responde."""

import pytest
from fastapi.testclient import TestClient

from app.api.contracts import PROVIDER_DOWN, error_example
from app.api.examples import REQUESTS, RESPONSES
from app.api.market import get_quote_service
from app.core.config import Settings
from app.core.rate_limit import PER_CLIENT_LIMIT
from app.main import create_app
from app.modules.market.quotes import QuoteService, SourceError

ROUTES = {
    "nfe": "/api/v1/fiscal/nfe/analyze",
    "rtc": "/api/v1/rtc/check",
    "reconciliation": "/api/v1/reconciliation/ofx-csv",
    "audit": "/api/v1/audit/journal-anomalies",
    "three_way": "/api/v1/ap/three-way-match",
    "invoice": "/api/v1/pf/fatura",
}


@pytest.fixture
def client():
    return TestClient(create_app(Settings(environment="test")))


def send(client, name, files=None):
    files = files or {
        field: (filename, content.encode())
        for field, (filename, content) in REQUESTS[name].items()
    }
    return client.post(ROUTES[name], files=files)


@pytest.mark.parametrize("name", ROUTES)
def test_documented_example_is_the_real_response(client, name):
    response = send(client, name)
    assert response.status_code == 200
    assert response.json() == RESPONSES[name]


def without_nulls(value):
    """O FastAPI omite campos nulos ao publicar exemplos no OpenAPI."""
    if isinstance(value, dict):
        return {k: without_nulls(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [without_nulls(v) for v in value]
    return value


@pytest.mark.parametrize("name", ROUTES)
def test_openapi_lists_errors_and_examples(client, name):
    operation = client.get("/openapi.json").json()["paths"][ROUTES[name]]["post"]
    responses = operation["responses"]
    for status in (400, 413, 415, 422, 429, 500):
        content = responses[str(status)]["content"]["application/json"]
        assert content["schema"]["$ref"].endswith("/ErrorResponse")
        assert content["example"] == error_example(status)
    published = responses["200"]["content"]["application/json"]["example"]
    assert published == without_nulls(RESPONSES[name])
    assert "Retry-After" in responses["429"]["headers"]


@pytest.mark.parametrize("name", [n for n in ROUTES if n != "rtc"])
def test_every_analysis_states_its_rules_version(name):
    assert RESPONSES[name]["rules_version"]


def test_file_and_rate_limit_errors_match_their_examples(client):
    empty = send(client, "audit", {"file": ("a.csv", b" ")})
    assert (empty.status_code, empty.json()) == (422, error_example(422))
    wrong = send(client, "audit", {"file": ("a.txt", b"x")})
    assert (wrong.status_code, wrong.json()) == (415, error_example(415))
    for _ in range(PER_CLIENT_LIMIT):
        limited = send(client, "audit", {"file": ("a.txt", b"x")})
    assert (limited.status_code, limited.json()) == (429, error_example(429))


def test_provider_failure_matches_the_documented_example(client):
    def down() -> bytes:
        raise SourceError("source_unavailable")

    client.app.dependency_overrides[get_quote_service] = lambda: QuoteService(fetch=down)
    response = client.get("/api/v1/market/quotes")
    assert (response.status_code, response.json()) == (200, PROVIDER_DOWN)
