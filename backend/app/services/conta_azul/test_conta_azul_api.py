"""Testes das rotas OAuth do Conta Azul (sem banco real, sem CA real)."""
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import conta_azul as api
from app.core.security import require_auth
from app.services.conta_azul import auth

BASE = "/api/v1/conta-azul"


@pytest.fixture
def anonimo():
    app = FastAPI()
    app.include_router(api.router)
    return TestClient(app, follow_redirects=False)


@pytest.fixture
def logado(anonimo):
    anonimo.app.dependency_overrides[require_auth] = lambda: {"sub": "teste"}
    return anonimo


@pytest.mark.parametrize("metodo,rota", [("GET", "/status"), ("GET", "/connect-url"), ("POST", "/disconnect")])
def test_rotas_exigem_jwt(anonimo, metodo, rota):
    with patch.object(api.auth, "desconectar") as desconectar:
        assert anonimo.request(metodo, BASE + rota).status_code == 401
    desconectar.assert_not_called()


def _callback(client, query, state_ok=True, erro=None):
    with patch.object(api.auth, "validar_e_consumir_state_no_banco", return_value=state_ok), \
         patch.object(api.auth, "exchange_code", side_effect=erro) as troca:
        resp = client.get(f"{BASE}/callback{query}")
    assert resp.status_code == 302
    destino, resultado = resp.headers["location"].split("?conta_azul=")
    assert destino == api.get_settings().frontend_url.rstrip("/") + "/dashboard"
    return resultado, troca


def test_callback_sem_jwt_conecta(anonimo):
    resultado, troca = _callback(anonimo, "?code=c&state=s")
    assert resultado == "sucesso"
    troca.assert_called_once_with("c")


@pytest.mark.parametrize("query,state_ok", [("?code=c&state=falso", False), ("?error=access_denied&state=s", True), ("", True)])
def test_callback_invalido_nao_troca_o_code(anonimo, query, state_ok):
    resultado, troca = _callback(anonimo, query, state_ok)
    assert resultado == "erro"
    troca.assert_not_called()


def test_callback_recusado_pelo_ca(anonimo):
    assert _callback(anonimo, "?code=c&state=s", erro=auth.ContaAzulAuthError("x"))[0] == "erro"


def test_status_e_connect_url(logado):
    conexao = {"conectado": False, "expira_em": None, "atualizado_em": None, "ambiente": "development"}
    with patch.object(api.auth, "status_conexao", return_value=conexao), \
         patch.object(api, "resumo_status", return_value={"dry_run": True}):
        assert logado.get(f"{BASE}/status").json() == {**conexao, "dry_run": True}
    with patch.object(api.auth, "get_authorization_url", return_value="https://login"):
        assert logado.get(f"{BASE}/connect-url").json() == {"url": "https://login"}


def test_disconnect(logado):
    with patch.object(api.auth, "desconectar"):
        resp = logado.post(f"{BASE}/disconnect")
    assert resp.status_code == 200 and resp.json() == {"conectado": False}
    with patch.object(api.auth, "desconectar", side_effect=auth.DesconexaoBloqueadaError("não")):
        assert logado.post(f"{BASE}/disconnect").status_code == 403
