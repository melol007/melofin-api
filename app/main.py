"""Ponto de entrada da API: uvicorn app.main:app"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import root_router
from app.core.config import APP_VERSION, Settings, get_settings
from app.core.errors import ErrorResponse, register_error_handlers
from app.core.rate_limit import RateLimitMiddleware
from app.core.uploads import UploadGuardMiddleware


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(
        title="MeloFin API",
        version=APP_VERSION,
        description=(
            "Triagem e preparação de workpapers fiscais e contábeis (portfólio). "
            "Não consulta a SEFAZ, não emite parecer tributário e não altera sistemas contábeis."
        ),
        debug=False,
        responses={422: {"model": ErrorResponse}},
    )
    app.state.settings = settings
    register_error_handlers(app)
    # O último adicionado é o mais externo: o CORS precisa envolver os demais.
    app.add_middleware(UploadGuardMiddleware, max_request_bytes=settings.max_request_bytes)
    app.add_middleware(RateLimitMiddleware)  # antes de ler o corpo
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_allowed_origins),
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
        allow_credentials=False,
    )
    app.include_router(root_router)
    return app


app = create_app()
