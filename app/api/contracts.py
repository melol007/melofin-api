"""Parte comum do OpenAPI: erros documentados e exemplos de request e response."""

import json
from typing import Any

from fastapi import Response
from pydantic import BaseModel

from app.api.examples import JSON_REQUESTS, REQUESTS, RESPONSES
from app.core.errors import ErrorResponse

# status -> (descrição, código de exemplo, mensagem de exemplo)
_UPLOAD_ERRORS = {
    400: ("Corpo multipart ilegível", "bad_request", "Requisição inválida."),
    413: ("Arquivo ou requisição acima do limite", "file_too_large", "Arquivo maior que o limite."),
    415: ("Arquivo de tipo não aceito", "unsupported_file_type",
          "Extensão de arquivo não suportada."),
    422: ("Parâmetro inválido ou arquivo que não pôde ser interpretado", "empty_file",
          "Arquivo vazio."),
    429: ("Limite de envios atingido", "rate_limited",
          "Muitas requisições. Tente novamente mais tarde."),
    500: ("Falha interna, sem detalhes do erro", "internal_error", "Erro interno."),
}


def error_example(status: int) -> dict[str, Any]:
    _, code, message = _UPLOAD_ERRORS[status]
    return {"error": {"code": code, "message": message, "details": []}}


def _errors() -> dict[int, dict[str, Any]]:
    responses: dict[int, dict[str, Any]] = {
        status: {
            "model": ErrorResponse,
            "description": description,
            "content": {"application/json": {"example": error_example(status)}},
        }
        for status, (description, _, _) in _UPLOAD_ERRORS.items()
    }
    responses[429]["headers"] = {
        "Retry-After": {"description": "Segundos até haver vaga", "schema": {"type": "integer"}}
    }
    return responses


def upload_contract(name: str) -> dict[str, Any]:
    """Argumentos de uma rota de envio: erros, exemplo de resposta e arquivos que o geram."""
    request = REQUESTS[name]
    parts = [f"`{field}` ({filename}):\n\n```\n{content.strip()}\n```"
             for field, (filename, content) in request.items()]
    return {
        "description": "Exemplo com dados fictícios.\n\n" + "\n\n".join(parts),
        "responses": {
            200: {"content": {"application/json": {"example": RESPONSES[name]}}},
            **_errors(),
        },
    }


# Falha do provedor não é erro HTTP: a resposta continua 200, com `failure` preenchido.
PROVIDER_DOWN = {
    "mode": "live_feed",
    "source": "brapi.dev",
    "currency": "BRL",
    "cache_seconds": 14400,
    "failure": "source_unavailable",
    "quotes": [
        {"symbol": symbol, "status": "unavailable", "price": None, "change_percent": None,
         "market_time": None, "age_seconds": None}
        for symbol in ("PETR4", "MGLU3", "VALE3", "ITUB4")
    ],
    "notice": (
        "Cotações atrasadas, apenas informativas; podem estar desatualizadas ou "
        "indisponíveis. Não são recomendação de investimento."
    ),
}

MARKET_CONTRACT: dict[str, Any] = {
    "responses": {
        200: {"content": {"application/json": {"examples": {
            "provider_unavailable": {"summary": "Provedor indisponível", "value": PROVIDER_DOWN}
        }}}},
        500: {
            "model": ErrorResponse,
            "description": _UPLOAD_ERRORS[500][0],
            "content": {"application/json": {"example": error_example(500)}},
        },
    }
}


def json_contract(name: str, field: str = "term_months") -> dict[str, Any]:
    """Como `upload_contract`, para as rotas que recebem JSON."""
    errors = {status: response for status, response in _errors().items()
              if status in (413, 422, 429, 500)}
    errors[413]["description"] = "Requisição acima do limite"
    errors[413]["content"] = {"application/json": {"example": {"error": {
        "code": "payload_too_large", "message": "Conteúdo maior que o limite.", "details": []}}}}
    errors[422]["description"] = "Parâmetro inválido ou combinação não simulável"
    errors[422]["content"] = {"application/json": {"example": {"error": {
        "code": "validation_error", "message": "Parâmetros inválidos.",
        "details": [{"field": f"body.{field}", "code": "less_than_equal"}]}}}}
    request = json.dumps(JSON_REQUESTS[name], ensure_ascii=False, indent=2)
    return {
        "description": f"Exemplo de request, com dados fictícios:\n\n```json\n{request}\n```",
        "responses": {
            200: {"content": {"application/json": {"example": RESPONSES[name]}}},
            **errors,
        },
    }


def get_contract(example: BaseModel) -> dict[str, Any]:
    """Rotas de consulta: exemplo no modo demonstração e falha interna."""
    return {
        "responses": {
            200: {"content": {"application/json": {"example": example.model_dump(mode="json")}}},
            500: MARKET_CONTRACT["responses"][500],
        }
    }


def pdf_contract() -> dict[str, Any]:
    """Rotas de relatório: devolvem PDF; os erros seguem o envelope JSON."""
    return {
        "response_class": Response,
        "responses": {
            200: {"description": "Relatório em PDF",
                  "content": {"application/pdf": {}}},
            **_errors(),
        },
    }
