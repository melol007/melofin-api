"""Configuração lida de variáveis de ambiente com prefixo MELOFIN_."""

from functools import lru_cache
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

APP_VERSION = "0.1.0"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MELOFIN_", frozen=True)

    environment: Literal["development", "test", "production"] = "development"
    # No ambiente: lista separada por vírgulas.
    cors_allowed_origins: Annotated[tuple[str, ...], NoDecode] = (
        "https://melofin.tech",
        "https://www.melofin.tech",
    )

    # Limites conservadores para os 512 MB do Render Free.
    max_upload_bytes: int = Field(default=5 * 1024 * 1024, gt=0)  # por arquivo
    max_request_bytes: int = Field(default=10 * 1024 * 1024, gt=0, le=25 * 1024 * 1024)
    max_upload_files: int = Field(default=5, gt=0, le=20)

    # False: /market/quotes devolve só dados fictícios e não chama a fonte externa.
    market_feed_enabled: bool = True
    # O mesmo para moedas/cripto (AwesomeAPI) e indicadores (Banco Central).
    fx_feed_enabled: bool = True
    indicators_feed_enabled: bool = True
    # Chaves opcionais, só no servidor. Nunca aparecem em respostas ou logs.
    brapi_token: SecretStr | None = None
    awesomeapi_token: SecretStr | None = None

    @model_validator(mode="after")
    def check_upload_limits(self) -> Self:
        if self.max_upload_bytes > self.max_request_bytes:
            raise ValueError("max_upload_bytes não pode exceder max_request_bytes")
        return self

    @field_validator("cors_allowed_origins", mode="before")
    @classmethod
    def split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.split(",")
        if isinstance(value, (list, tuple)):
            return tuple(str(item).strip().rstrip("/") for item in value if str(item).strip())
        return value

    @field_validator("cors_allowed_origins")
    @classmethod
    def validate_origins(cls, origins: tuple[str, ...]) -> tuple[str, ...]:
        for origin in origins:
            parts = urlsplit(origin)
            if (
                "*" in origin
                or parts.scheme not in ("http", "https")
                or not parts.netloc
                or origin != f"{parts.scheme}://{parts.netloc}"
            ):
                raise ValueError(f"origem CORS inválida: {origin!r}")
        return origins

    @model_validator(mode="after")
    def require_https_in_production(self) -> Self:
        if self.environment == "production" and any(
            not origin.startswith("https://") for origin in self.cors_allowed_origins
        ):
            raise ValueError("em produção, todas as origens CORS devem usar https")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
