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


# --- ações por pagamento ---------------------------------------------------------------------
UID = "11111111-1111-1111-1111-111111111111"


@pytest.mark.parametrize("metodo,rota", [
    ("POST", "/sync/bulk"), ("GET", "/contatos?search=ana"), ("GET", "/empresa"), ("GET", "/escolhas"),
    ("POST", f"/payments/{UID}/ignorar"), ("POST", f"/payments/{UID}/restaurar"),
])
def test_acoes_exigem_jwt(anonimo, metodo, rota):
    assert anonimo.request(metodo, BASE + rota).status_code == 401


def test_bulk_repassa_os_uids_e_valida_a_lista(logado):
    with patch.object(api, "sync_conta_azul_stream", return_value=iter(["data: {}\n\n"])) as stream:
        resp = logado.post(f"{BASE}/sync/bulk", json={"payment_uids": [UID]})
        assert resp.status_code == 200 and resp.headers["content-type"].startswith("text/event-stream")
        stream.assert_called_once_with([UID], [])
        assert logado.post(f"{BASE}/sync/bulk", json={"order_uids": [UID]}).status_code == 200
        stream.assert_called_with([], [UID])
        for lista in ([], ["nao-e-uuid"], [UID] * 501):
            assert logado.post(f"{BASE}/sync/bulk", json={"payment_uids": lista}).status_code == 422
    assert stream.call_count == 2


@pytest.mark.parametrize("erro,status", [
    (None, 200), (auth.ContaAzulAuthError("x"), 409), (api.ContaAzulApiError(500, "x", "s"), 502),
])
def test_buscar_contatos(logado, erro, status):
    with patch.object(api.contatos, "pesquisar", return_value=[], side_effect=erro):
        assert logado.get(f"{BASE}/contatos", params={"search": "ana"}).status_code == status


def test_busca_curta_nao_chama_o_ca(logado):
    with patch.object(api.contatos, "pesquisar") as busca:
        assert logado.get(f"{BASE}/contatos", params={"search": "an"}).status_code == 422
    busca.assert_not_called()


@pytest.mark.parametrize("erro,status", [
    (None, 200), (api.PagamentoNaoEncontradoError("x"), 404),
    (api.AcaoInvalidaError("x"), 409), (api.SyncEmAndamentoError("x"), 409),
])
def test_ignorar_e_restaurar(logado, erro, status):
    for nome, rota in (("ignorar_payment", "ignorar"), ("restaurar_payment", "restaurar")):
        with patch.object(api, nome, side_effect=erro):
            assert logado.post(f"{BASE}/payments/{UID}/{rota}").status_code == status


@pytest.mark.parametrize("metodo,rota", [("GET", "/baixas"), ("POST", "/baixas/processar"), ("POST", "/baixas/tentar-de-novo")])
def test_baixas_com_banco_desatualizado_dao_503_legivel(logado, metodo, rota):
    """Migração pendente: 503 com a instrução, nunca UndefinedColumn → 500 ("Network Error" no front)."""
    with patch.object(api.fila_baixas, "schema_pronto", return_value=False), \
         patch.object(api.baixas, "resumo") as resumo, patch.object(api.baixas, "processar_fila") as fila:
        r = logado.request(metodo, BASE + rota)
    assert r.status_code == 503 and r.json()["detail"] == api.fila_baixas.MSG_SCHEMA
    resumo.assert_not_called(); fila.assert_not_called()


def test_resumo_das_baixas_com_banco_em_dia(logado):
    with patch.object(api.fila_baixas, "schema_pronto", return_value=True), \
         patch.object(api.baixas, "resumo", return_value={"feitas": 2}):
        assert logado.get(f"{BASE}/baixas").json() == {"feitas": 2}
