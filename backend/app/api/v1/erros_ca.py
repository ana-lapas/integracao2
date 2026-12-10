"""Falhas ao falar com o Conta Azul → HTTP, igual em todos os routers."""
from collections.abc import Iterator
from contextlib import contextmanager

import httpx
from fastapi import HTTPException

from app.services.conta_azul.auth import ContaAzulAuthError
from app.services.conta_azul.receitas import ContaAzulApiError, traduzir_erro_para_usuario


def mensagem_ca(exc: Exception) -> str:
    """Texto para a tela."""
    if isinstance(exc, ContaAzulAuthError):
        return "Conta Azul desconectado. Conecte em Configurações."
    return traduzir_erro_para_usuario(exc)


@contextmanager
def erros_ca() -> Iterator[None]:
    """Nunca 401: o front o leria como login expirado."""
    try:
        yield
    except ContaAzulAuthError as e:
        raise HTTPException(409, mensagem_ca(e)) from e
    except (ContaAzulApiError, httpx.HTTPError) as e:
        raise HTTPException(502, mensagem_ca(e)) from e
