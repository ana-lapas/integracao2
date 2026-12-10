"""Configuração do Conta Azul (variáveis CONTA_AZUL_* + ENCRYPTION_KEY)."""
from datetime import date
from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class ContaAzulSettings(BaseSettings):
    """Lê variáveis CONTA_AZUL_* do ambiente ou do .env (mesmo padrão de EskolareSettings)."""

    model_config = SettingsConfigDict(
        env_prefix="CONTA_AZUL_", env_file=".env", extra="ignore", populate_by_name=True
    )

    # Qual conta do CA este processo usa. Valor fora da lista falha na subida (evita typo em produção).
    env: Literal["production", "development"] = "production"
    client_id: str = ""
    client_secret: SecretStr = SecretStr("")              # nunca aparece em repr/log
    redirect_uri: str = ""                                 # byte-a-byte igual ao painel do CA
    dry_run: bool = True                                   # seguro por padrão: sem env → simula, não envia
    data_corte: date = date(2020, 1, 1)                    # RN-01: orders com date_created >= corte
    auth_url: str = "https://login.contaazul.com/#/oauth/authorize"
    token_url: str = "https://api-v2.contaazul.com/oauth/token"
    api_base_url: str = "https://api-v2.contaazul.com"
    frontend_url: str = "http://localhost:5173"            # destino do redirect pós-callback
    timeout_seconds: float = 30.0
    # Mesma chave do Streamlit (pgcrypto) — variável sem prefixo, compartilhada
    encryption_key: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("ENCRYPTION_KEY", "encryption_key")
    )


@lru_cache
def get_settings() -> ContaAzulSettings:
    """Instância única (o .env não muda com o processo rodando)."""
    return ContaAzulSettings()


# RN-11: tabelas cujos UUIDs pertencem a UMA conta do CA: cada ambiente tem a sua cópia
_TABELAS_POR_AMBIENTE = frozenset({
    "conta_azul_config", "conta_azul_contato", "mapeamento_categorias", "eskolare_products",
    "identidade_contato_ca",
})


def tabela(nome: str) -> str:
    """Nome físico da tabela no ambiente atual (`_dev` fora de produção).

    As tabelas sem sufixo são as de produção, que o Streamlit também usa.
    Lista fechada: o retorno pode ser interpolado em SQL com segurança.
    """
    if nome not in _TABELAS_POR_AMBIENTE:
        raise ValueError(f"Tabela sem separação por ambiente: {nome}")
    return f"public.{nome}" + ("" if get_settings().env == "production" else "_dev")
