"""OAuth do Conta Azul: state, troca de code, criptografia e token sempre válido.

Migrado de `conta_azul_v1.py` (Streamlit). Mudanças:
- httpx com timeout (em vez de requests sem timeout);
- espera pelo lock com limite (a versão antiga recursava sem fim);
- 400/401 no refresh → ContaAzulAuthError (antes 401 caía num raise_for_status genérico);
- `oauth_states` já existe: sem CREATE TABLE em runtime.

`conta_azul_credentials` é compartilhada com o Streamlit: mesmo ENCRYPTION_KEY e
mesmo advisory lock ('ca_token_refresh'), então os dois apps nunca renovam juntos.
Cada ambiente (CONTA_AZUL_ENV) tem a sua linha, achada por `environment`, nunca pelo id.
"""
import base64
import logging
import secrets
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx
from sqlalchemy import text

from app.database import engine
from app.integrations.eskolare.utils import como_utc
from .settings import get_settings

logger = logging.getLogger(__name__)

LOCK_KEY = "ca_token_refresh"      # NÃO mudar: o Streamlit usa a mesma chave
LOCK_ESPERAS = 10                  # tentativas de pegar o lock (×2 s)
OAUTH_SCOPE = "openid profile aws.cognito.signin.user.admin"

# Cache em RAM do access_token (evita ir ao banco a cada chamada)
_CACHED_ACCESS_TOKEN: str | None = None
_CACHED_EXPIRES_AT: datetime | None = None


class ContaAzulAuthError(Exception):
    """Falha permanente de autenticação: retry não resolve, é preciso refazer o OAuth.

    Quem captura deve abortar o sync sem marcar itens como erro.
    """


class DesconexaoBloqueadaError(Exception):
    """Produção não pode ser desconectada por aqui: o Streamlit usa a mesma credencial."""


# --- criptografia (pgcrypto, compatível com o Streamlit) ---------------------------
def _chave() -> str | None:
    key = get_settings().encryption_key
    return key.get_secret_value() if key else None


def _encrypt_token(token: str) -> str:
    """Criptografa e devolve em Base64 (coluna TEXT). Sem chave → texto puro (legado)."""
    key = _chave()
    if not key:
        return token
    with engine.begin() as conn:
        return conn.execute(
            text("SELECT encode(pgp_sym_encrypt(:token, :key), 'base64')"),
            {"token": token, "key": key},
        ).scalar()


def _decrypt_token(encrypted: str | None) -> str | None:
    key = _chave()
    if not key or not encrypted:
        return encrypted
    with engine.begin() as conn:
        return conn.execute(
            text("SELECT pgp_sym_decrypt(decode(:encrypted, 'base64'), :key)"),
            {"encrypted": encrypted, "key": key},
        ).scalar()


# --- state do OAuth (anti-CSRF, uso único, 10 min) -----------------------------------
def gerar_e_salvar_state() -> str:
    state = secrets.token_urlsafe(32)
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM oauth_states WHERE expires_at < NOW()"))
        conn.execute(text("INSERT INTO oauth_states (state) VALUES (:state)"), {"state": state})
    return state


def validar_e_consumir_state_no_banco(state: str) -> bool:
    """True se o state existia e não tinha expirado. Consome (DELETE) na mesma query."""
    if not state:
        return False
    with engine.begin() as conn:
        row = conn.execute(
            text("DELETE FROM oauth_states WHERE state = :state AND expires_at > NOW() RETURNING state"),
            {"state": state},
        ).fetchone()
    return row is not None


# --- credenciais no banco -------------------------------------------------------------
def _invalidar_cache_token() -> None:
    """Limpa o cache em RAM. Chamar ao receber 401 da API."""
    global _CACHED_ACCESS_TOKEN, _CACHED_EXPIRES_AT
    _CACHED_ACCESS_TOKEN = None
    _CACHED_EXPIRES_AT = None


def _get_credentials() -> dict | None:
    with engine.connect() as conn:
        row = conn.execute(text(
            "SELECT id, access_token, refresh_token, expires_at, atualizado_em "
            "FROM conta_azul_credentials WHERE environment = :env"
        ), {"env": get_settings().env}).first()
    if not row:
        return None
    return {
        "id": row.id,
        "access_token": _decrypt_token(row.access_token),
        "refresh_token": _decrypt_token(row.refresh_token),
        "expires_at": row.expires_at,
        "atualizado_em": row.atualizado_em,
    }


def _save_credentials(access_token: str, refresh_token: str, expires_in: int) -> None:
    """Salva de forma atômica. CRÍTICO: o refresh_token é rotacionado pelo CA;
    se este save falhar, o token novo se perde e o antigo já é inválido."""
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=int(expires_in))
    params = {"env": get_settings().env, "a": _encrypt_token(access_token), "r": _encrypt_token(refresh_token), "e": expires_at}
    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO public.conta_azul_credentials (environment, access_token, refresh_token, expires_at, atualizado_em)
            VALUES (:env, :a, :r, :e, NOW())
            ON CONFLICT (environment) DO UPDATE SET
                access_token = EXCLUDED.access_token,
                refresh_token = EXCLUDED.refresh_token,
                expires_at = EXCLUDED.expires_at,
                atualizado_em = NOW()
        """), params)


def status_conexao() -> dict:
    """Estado da conexão para o Dashboard. Nunca devolve tokens. Não chama o CA."""
    env = get_settings().env
    with engine.connect() as conn:
        row = conn.execute(text(
            "SELECT refresh_token IS NOT NULL AND refresh_token <> '' AS ok, expires_at, atualizado_em "
            "FROM conta_azul_credentials WHERE environment = :env"
        ), {"env": env}).first()
    return {
        "conectado": bool(row and row.ok),
        "expira_em": row.expires_at if row else None,
        "atualizado_em": row.atualizado_em if row else None,
        "ambiente": env,
    }


def desconectar() -> None:
    """Apaga a credencial do ambiente atual (idempotente). Nunca a de produção."""
    env = get_settings().env
    if env == "production":
        raise DesconexaoBloqueadaError("A credencial de produção não pode ser apagada por aqui.")
    with engine.begin() as conn:
        # Espera uma renovação em andamento: senão ela regravaria o token após o DELETE
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": LOCK_KEY})
        conn.execute(text("DELETE FROM public.conta_azul_credentials WHERE environment = :env"), {"env": env})
    _invalidar_cache_token()
    logger.info("[OAUTH] credencial de %s apagada", env)


# --- token -----------------------------------------------------------------------------
def _basic_auth_headers() -> dict:
    s = get_settings()
    basic = base64.b64encode(f"{s.client_id}:{s.client_secret.get_secret_value()}".encode()).decode()
    return {"Authorization": f"Basic {basic}", "Content-Type": "application/x-www-form-urlencoded"}


def _refresh_token(current_refresh_token: str) -> str:
    """Renova no CA e persiste. Levanta ContaAzulAuthError em falha permanente;
    erro de rede/5xx sobe como httpx.HTTPError (transiente)."""
    s = get_settings()
    resp = httpx.post(
        s.token_url, headers=_basic_auth_headers(), timeout=s.timeout_seconds,
        data={"grant_type": "refresh_token", "refresh_token": current_refresh_token},
    )
    if resp.status_code in (400, 401):
        # refresh inválido: rotacionado por outro processo, expirado ou revogado
        try:
            err = resp.json()
            motivo = f"{err.get('error_subtype') or err.get('error', 'desconhecido')}: {err.get('error_description', '')}"
        except ValueError:
            motivo = resp.text[:300]
        logger.critical("Renovação do token CA recusada (%d): %s", resp.status_code, motivo)
        raise ContaAzulAuthError(f"Refresh recusado pelo Conta Azul: {motivo}")
    resp.raise_for_status()   # 5xx etc.: transiente

    try:
        tokens = resp.json()
        access, refresh = tokens["access_token"], tokens["refresh_token"]
        expires_in = tokens.get("expires_in", 3600)
    except (KeyError, ValueError) as e:
        raise ContaAzulAuthError("Resposta do CA sem os campos de token esperados.") from e

    try:
        _save_credentials(access, refresh, expires_in)
    except Exception as e:
        logger.critical("FALHA AO PERSISTIR CREDENCIAIS ROTACIONADAS — OAuth manual necessário")
        raise ContaAzulAuthError("Não foi possível salvar as credenciais renovadas. Reconecte o Conta Azul.") from e
    return access


def _get_valid_access_token() -> str:
    """Access token válido; renova sob advisory lock (distribuído) quando necessário.

    1. Cache em RAM com folga de 5 min → retorna.
    2. Tenta o lock. Ocupado → outro processo renovando: espera 2 s e tenta de novo
       (até LOCK_ESPERAS vezes). Pegou → relê do banco, renova se preciso, salva, libera.
    """
    global _CACHED_ACCESS_TOKEN, _CACHED_EXPIRES_AT
    for _ in range(LOCK_ESPERAS):
        agora = datetime.now(timezone.utc)
        exp_cache = como_utc(_CACHED_EXPIRES_AT)
        if _CACHED_ACCESS_TOKEN and exp_cache and agora + timedelta(minutes=5) < exp_cache:
            return _CACHED_ACCESS_TOKEN

        with engine.connect() as conn:   # lock e unlock na MESMA conexão
            if not conn.execute(text("SELECT pg_try_advisory_lock(hashtext(:k))"), {"k": LOCK_KEY}).scalar():
                logger.info("Renovação do token CA em andamento em outro processo; aguardando...")
                time.sleep(2)
                continue
            try:
                creds = _get_credentials()
                if not creds or not creds.get("access_token"):
                    raise ContaAzulAuthError("Conta Azul não conectado. Clique em 'Conectar'.")
                exp_banco = como_utc(creds.get("expires_at"))
                if exp_banco and agora + timedelta(minutes=2) < exp_banco:
                    _CACHED_ACCESS_TOKEN, _CACHED_EXPIRES_AT = creds["access_token"], exp_banco
                    return _CACHED_ACCESS_TOKEN
                if not creds.get("refresh_token"):
                    raise ContaAzulAuthError("Refresh token ausente. Reconecte o Conta Azul.")

                logger.info("Token CA expirado; renovando (sob lock)")
                novo = _refresh_token(creds["refresh_token"])
                pos = _get_credentials()
                _CACHED_ACCESS_TOKEN = novo
                _CACHED_EXPIRES_AT = como_utc(pos.get("expires_at")) if pos else agora + timedelta(hours=1)
                return novo
            finally:
                try:
                    conn.execute(text("SELECT pg_advisory_unlock(hashtext(:k))"), {"k": LOCK_KEY})
                    conn.commit()
                except Exception:
                    logger.exception("Falha ao liberar advisory lock do token")
    raise ContaAzulAuthError("Tempo esgotado aguardando a renovação do token por outro processo.")


# --- fluxo de autorização (endpoints) --------------------------------------------------
def get_authorization_url() -> str:
    """URL de login do CA com state salvo no banco."""
    s = get_settings()
    state = gerar_e_salvar_state()
    params = urlencode({
        "response_type": "code", "client_id": s.client_id, "redirect_uri": s.redirect_uri,
        "state": state, "scope": OAUTH_SCOPE,
    })
    logger.info("[OAUTH] URL gerada state=%s... redirect_uri=%s", state[:6], s.redirect_uri)
    return f"{s.auth_url}?{params}"


def exchange_code(code: str) -> None:
    """Troca o code por tokens e salva. Levanta ContaAzulAuthError se o CA recusar."""
    s = get_settings()
    resp = httpx.post(
        s.token_url, headers=_basic_auth_headers(), timeout=s.timeout_seconds,
        data={"grant_type": "authorization_code", "code": code, "redirect_uri": s.redirect_uri},
    )
    if not resp.is_success:
        logger.error("[OAUTH] troca de code recusada (%d): %s", resp.status_code, resp.text[:300])
        raise ContaAzulAuthError(f"Conta Azul recusou a autorização (HTTP {resp.status_code}).")
    try:
        tokens = resp.json()
        access, refresh = tokens["access_token"], tokens["refresh_token"]
    except (KeyError, ValueError) as e:
        raise ContaAzulAuthError("Resposta do CA sem os campos de token esperados.") from e
    _save_credentials(access, refresh, tokens.get("expires_in", 3600))
    _invalidar_cache_token()
    logger.info("[OAUTH] tokens obtidos e salvos")
