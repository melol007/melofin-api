"""Erros, CORS, health e limites de upload. Somente dados sintéticos."""

import hashlib

import pytest
from fastapi import UploadFile
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.config import Settings
from app.core.uploads import read_uploads
from app.main import create_app

ORIGIN = "https://melofin.tech"
MIB = 1024 * 1024
SECRET = "DADO-SIGILOSO-123"


@pytest.fixture
def client(monkeypatch):
    for name in ("MELOFIN_ENVIRONMENT", "MELOFIN_CORS_ALLOWED_ORIGINS", "MELOFIN_MAX_UPLOAD_BYTES",
                 "MELOFIN_MAX_REQUEST_BYTES", "MELOFIN_MAX_UPLOAD_FILES"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings(environment="test")
    app = create_app(settings)

    @app.post("/_upload")
    async def upload(files: list[UploadFile]):
        parsed = await read_uploads(
            files, allowed_extensions=(".xml", ".csv", ".zip"), settings=settings
        )
        return {
            "rolled": [f.file._rolled for f in files],
            "sha256": [item.sha256 for item in parsed],
        }

    @app.post("/_boom")
    def boom():
        raise ValueError(SECRET)

    @app.get("/_number")
    def number(n: int):
        return n

    return TestClient(app, headers={"Origin": ORIGIN})


def post_files(client, *files):
    return client.post("/_upload", files=[("files", item) for item in files])


def assert_error(response, status, code):
    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert response.headers["access-control-allow-origin"] == ORIGIN


def test_health_routes(client):
    assert client.get("/healthz").json()["environment"] == "test"
    assert client.get("/api/v1/health").json()["status"] == "ok"


@pytest.mark.parametrize(("origin", "status"), [(ORIGIN, 200), ("https://evil.example", 400)])
def test_cors_preflight(client, origin, status):
    response = client.options(
        "/_upload", headers={"Origin": origin, "Access-Control-Request-Method": "POST"}
    )
    assert response.status_code == status


def test_http_errors_use_envelope(client):
    assert_error(client.get("/nao-existe"), 404, "not_found")
    assert_error(client.post("/healthz"), 405, "method_not_allowed")


def test_validation_error_does_not_echo_input(client):
    response = client.get("/_number", params={"n": SECRET})
    assert_error(response, 422, "validation_error")
    assert SECRET not in response.text


def test_unhandled_error_is_hidden_from_response_and_log(client, caplog):
    response = client.post("/_boom")
    assert_error(response, 500, "internal_error")
    assert response.headers["cache-control"] == "no-store"
    assert SECRET not in response.text
    assert "type=ValueError" in caplog.text
    assert SECRET not in caplog.text


def test_upload_stays_in_memory(client):
    data = b"a;b\n" * (MIB // 2)  # 2 MiB, acima do limiar padrão do Starlette
    response = post_files(client, ("razao.csv", data))
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {"rolled": [False], "sha256": [hashlib.sha256(data).hexdigest()]}


@pytest.mark.parametrize(
    ("filename", "data", "status", "code"),
    [
        ("a.exe", b"x", 415, "unsupported_file_type"),
        ("a.csv", b"", 422, "empty_file"),
        ("a.csv", b"a\x00b", 415, "content_mismatch"),
        ("a.xml", b"PK\x03\x04", 415, "content_mismatch"),
        ("a.csv", b"a" * (5 * MIB + 1), 413, "file_too_large"),
        ("a.csv", b"a" * (10 * MIB), 413, "payload_too_large"),
    ],
    ids=["extension", "empty", "binary", "not-xml", "file-limit", "request-limit"],
)
def test_upload_rejections(client, filename, data, status, code):
    assert_error(post_files(client, (filename, data)), status, code)


def test_too_many_files(client):
    assert_error(post_files(client, *[("a.csv", b"1")] * 6), 413, "too_many_files")


def test_chunked_body_is_limited(client):
    def body():
        yield b'--B\r\nContent-Disposition: form-data; name="files"; filename="a.csv"\r\n\r\n'
        for _ in range(11):
            yield b"a" * MIB
        yield b"\r\n--B--\r\n"

    response = client.post(
        "/_upload", content=body(), headers={"Content-Type": "multipart/form-data; boundary=B"}
    )
    assert_error(response, 413, "payload_too_large")


@pytest.mark.parametrize(
    "kwargs",
    [
        {"cors_allowed_origins": "*"},
        {"environment": "production", "cors_allowed_origins": "http://melofin.tech"},
        {"max_upload_bytes": 20 * MIB},
    ],
)
def test_unsafe_settings_are_rejected(kwargs):
    with pytest.raises(ValidationError):
        Settings(**kwargs)
