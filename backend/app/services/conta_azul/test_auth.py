"""Testes de auth.py (sem banco real, sem CA real)."""
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from app.services.conta_azul import auth


@pytest.fixture(autouse=True)
def limpa_cache():
    auth._invalidar_cache_token()
    yield
    auth._invalidar_cache_token()


def test_cache_valido_nao_toca_o_banco():
    auth._CACHED_ACCESS_TOKEN = "tok"
    auth._CACHED_EXPIRES_AT = datetime.now(timezone.utc) + timedelta(hours=1)
    with patch.object(auth, "engine") as engine:
        assert auth._get_valid_access_token() == "tok"
    engine.connect.assert_not_called()


def test_lock_ocupado_espera_limitada_e_desiste():
    engine = MagicMock()
    engine.connect.return_value.__enter__.return_value.execute.return_value.scalar.return_value = False
    with patch.object(auth, "engine", engine), patch.object(auth.time, "sleep") as sleep:
        with pytest.raises(auth.ContaAzulAuthError):
            auth._get_valid_access_token()
    assert sleep.call_count == auth.LOCK_ESPERAS


def test_token_do_banco_ainda_valido_vai_para_o_cache():
    engine = MagicMock()
    engine.connect.return_value.__enter__.return_value.execute.return_value.scalar.return_value = True
    creds = {"access_token": "do-banco", "refresh_token": "r",
             "expires_at": datetime.now(timezone.utc) + timedelta(hours=1)}
    with patch.object(auth, "engine", engine), patch.object(auth, "_get_credentials", return_value=creds), \
         patch.object(auth, "_refresh_token") as refresh:
        assert auth._get_valid_access_token() == "do-banco"
    refresh.assert_not_called()
    assert auth._CACHED_ACCESS_TOKEN == "do-banco"


def test_sem_credencial_levanta_auth_error():
    engine = MagicMock()
    engine.connect.return_value.__enter__.return_value.execute.return_value.scalar.return_value = True
    with patch.object(auth, "engine", engine), patch.object(auth, "_get_credentials", return_value=None):
        with pytest.raises(auth.ContaAzulAuthError):
            auth._get_valid_access_token()


@pytest.mark.parametrize("status", [400, 401])
def test_refresh_recusado_levanta_auth_error(status):
    resp = httpx.Response(status, json={"error": "invalid_grant", "error_description": "expirado"},
                          request=httpx.Request("POST", "https://x"))
    with patch.object(auth.httpx, "post", return_value=resp), patch.object(auth, "_save_credentials") as save:
        with pytest.raises(auth.ContaAzulAuthError):
            auth._refresh_token("r-velho")
    save.assert_not_called()


def test_refresh_ok_salva_tokens_rotacionados():
    resp = httpx.Response(200, json={"access_token": "a2", "refresh_token": "r2", "expires_in": 3600},
                          request=httpx.Request("POST", "https://x"))
    with patch.object(auth.httpx, "post", return_value=resp), patch.object(auth, "_save_credentials") as save:
        assert auth._refresh_token("r1") == "a2"
    save.assert_called_once_with("a2", "r2", 3600)


def test_url_de_autorizacao_tem_state_e_redirect():
    with patch.object(auth, "gerar_e_salvar_state", return_value="STATE123"):
        url = auth.get_authorization_url()
    q = parse_qs(urlparse(url.replace("#/", "")).query)
    assert q["state"] == ["STATE123"]
    assert q["redirect_uri"] == [auth.get_settings().redirect_uri]
    assert q["response_type"] == ["code"]


# --- ambientes -----------------------------------------------------------------------------
@pytest.mark.parametrize("env", ["production", "development"])
def test_credenciais_sao_lidas_e_gravadas_por_ambiente(env):
    engine, settings = MagicMock(), MagicMock(env=env, encryption_key=None)
    leitura = engine.connect.return_value.__enter__.return_value.execute
    leitura.return_value.first.return_value = None
    escrita = engine.begin.return_value.__enter__.return_value.execute
    with patch.object(auth, "engine", engine), patch.object(auth, "get_settings", return_value=settings):
        assert auth._get_credentials() is None
        assert auth.status_conexao()["conectado"] is False
        auth._save_credentials("a", "r", 3600)
    for chamada in leitura.call_args_list:
        assert "WHERE environment = :env" in str(chamada.args[0]) and chamada.args[1] == {"env": env}
    sql, params = escrita.call_args.args
    assert "ON CONFLICT (environment)" in str(sql) and params["env"] == env
    assert "VALUES (1" not in str(sql)          # id fixo sobrescreveria o token de produção


@pytest.mark.parametrize("env,esperado", [("production", "public.conta_azul_config"),
                                          ("development", "public.conta_azul_config_dev")])
def test_tabela_por_ambiente(env, esperado):
    from app.services.conta_azul import settings as st
    with patch.object(st, "get_settings", return_value=MagicMock(env=env)):
        assert st.tabela("conta_azul_config") == esperado
        with pytest.raises(ValueError):
            st.tabela("eskolare_orders")


def test_ambiente_desconhecido_falha_na_subida(monkeypatch):
    from app.services.conta_azul.settings import ContaAzulSettings
    monkeypatch.setenv("CONTA_AZUL_ENV", "prod")
    with pytest.raises(ValueError):
        ContaAzulSettings()


# --- desconectar ---------------------------------------------------------------------------
def test_desconectar_apaga_so_o_ambiente_atual_e_limpa_o_cache():
    auth._CACHED_ACCESS_TOKEN = "tok"
    engine = MagicMock()
    execute = engine.begin.return_value.__enter__.return_value.execute
    with patch.object(auth, "engine", engine), \
         patch.object(auth, "get_settings", return_value=MagicMock(env="development")):
        auth.desconectar()
    lock, delete = execute.call_args_list
    assert "pg_advisory_xact_lock" in str(lock.args[0]) and lock.args[1] == {"k": auth.LOCK_KEY}
    assert "DELETE" in str(delete.args[0]) and "WHERE environment = :env" in str(delete.args[0])
    assert delete.args[1] == {"env": "development"}
    assert auth._CACHED_ACCESS_TOKEN is None


def test_desconectar_nunca_apaga_producao():
    with patch.object(auth, "engine") as engine, \
         patch.object(auth, "get_settings", return_value=MagicMock(env="production")):
        with pytest.raises(auth.DesconexaoBloqueadaError):
            auth.desconectar()
    engine.begin.assert_not_called()


# --- troca do code -------------------------------------------------------------------------
def _trocar(status, **corpo):
    resp = httpx.Response(status, request=httpx.Request("POST", "https://x"), **corpo)
    with patch.object(auth.httpx, "post", return_value=resp), patch.object(auth, "_save_credentials") as save:
        try:
            auth.exchange_code("c")
        except auth.ContaAzulAuthError:
            return save, True
    return save, False


def test_exchange_code_salva_tokens():
    save, recusado = _trocar(200, json={"access_token": "a", "refresh_token": "r", "expires_in": 60})
    assert not recusado
    save.assert_called_once_with("a", "r", 60)


@pytest.mark.parametrize("status,corpo", [
    (400, {"json": {"error": "invalid_grant"}}), (500, {"text": "x"}),
    (200, {"json": {"access_token": "a"}}), (200, {"text": "<html>"}),
])
def test_exchange_code_recusado_ou_incompleto_nao_salva(status, corpo):
    save, recusado = _trocar(status, **corpo)
    assert recusado
    save.assert_not_called()


def test_criptografia_usa_base64_nos_dois_sentidos():
    engine = MagicMock()
    execute = engine.begin.return_value.__enter__.return_value.execute
    with patch.object(auth, "engine", engine), patch.object(auth, "_chave", return_value="k"):
        auth._encrypt_token("t")
        auth._decrypt_token("dA==")
    cifra, decifra = (str(c.args[0]) for c in execute.call_args_list)
    assert "encode(pgp_sym_encrypt(" in cifra and "'base64'" in cifra
    assert "pgp_sym_decrypt(decode(" in decifra and "'base64'" in decifra
