from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class EskolareSettings(BaseSettings):
    """Lê variáveis ESKOLARE_* do ambiente ou do .env."""

    model_config = SettingsConfigDict(
        env_prefix="ESKOLARE_", env_file=".env", extra="ignore"
    )

    token: SecretStr                       # nunca aparece em repr/log
    env: Literal["production", "development"] = "production"
    institution_slug: str | None = None    # identificador, não é usado na autenticação
    timeout_seconds: float = 30.0
    max_retries: int = 3                   # tentativas extras após a primeira