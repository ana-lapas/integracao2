# services/conta_azul.py
import os
import base64
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple
from dotenv import load_dotenv, find_dotenv
import requests
from sqlalchemy import create_engine, text
from app.database import engine, SessionLocal
from app.services.sofia_api import SofiaAPI 
import time
logger = logging.getLogger(__name__)

# ------------------------------------------------------------------------------
# Configurações (via secrets do Streamlit)
# ------------------------------------------------------------------------------

load_dotenv(find_dotenv())

CLIENT_ID = os.getenv("CLIENT_ID")
CLIENT_SECRET = os.getenv("CLIENT_SECRET")
REDIRECT_URI = os.getenv("REDIRECT_URI")
ENCRYPTION_KEY = os.getenv("ENCRYPTION_KEY")  # None se não existir

TOKEN_URL = os.getenv("TOKEN_URL")
AUTH_URL = os.getenv("AUTHORIZATION_URL")
API_BASE_URL = os.getenv("API_BASE_URL")

# --- CACHE EM MEMÓRIA DO TOKEN ---
_CACHED_ACCESS_TOKEN = None
_CACHED_EXPIRES_AT = None

class ContaAzulAuthError(Exception):
    """Erro permanente de autenticação com o Conta Azul.
    
    Diferente de erros transientes (rede, 500, timeout), este erro indica
    que NÃO adianta retry — é necessário refazer o OAuth flow manualmente.
    
    Quando levantada, o chamador deve:
    1. Abortar o sync em andamento
    2. NÃO marcar os itens como falha permanente
    3. Enviar alerta ao administrador
    """
    pass

import secrets
from sqlalchemy import text
from app.database import engine

def _encrypt_token(token: str) -> str:
    """Criptografa e converte para Base64 (compatível com coluna TEXT)."""
    if not ENCRYPTION_KEY:
        return token
    with engine.begin() as conn:
        return conn.execute(
            text("SELECT encode(pgp_sym_encrypt(:token, :key), 'base64')"),
            {"token": token, "key": ENCRYPTION_KEY},
        ).scalar()

def _decrypt_token(encrypted_token: str) -> str:
    """Decodifica Base64 para bytea e descriptografa."""
    if not ENCRYPTION_KEY or not encrypted_token:
        return encrypted_token
    with engine.begin() as conn:
        return conn.execute(
            text("SELECT pgp_sym_decrypt(decode(:encrypted, 'base64'), :key)"),
            {"encrypted": encrypted_token, "key": ENCRYPTION_KEY},
        ).scalar()
        
def gerar_e_salvar_state() -> str:
    """Chame ao montar a URL de autorização da Conta Azul."""
    state = secrets.token_urlsafe(32)
    with engine.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS oauth_states (
                state TEXT PRIMARY KEY,
                expires_at TIMESTAMP NOT NULL DEFAULT (NOW() + INTERVAL '10 minutes')
            );
        """))
        # Limpa states expirados e salva o novo
        conn.execute(text("DELETE FROM oauth_states WHERE expires_at < NOW()"))
        conn.execute(
            text("INSERT INTO oauth_states (state) VALUES (:state)"),
            {"state": state},
        )
    return state

def validar_e_consumir_state_no_banco(state: str) -> bool:
    """Chame no callback (?code=...&state=...)."""
    with engine.begin() as conn:
        row = conn.execute(
            text("""
                DELETE FROM oauth_states
                WHERE state = :state AND expires_at > NOW()
                RETURNING state
            """),
            {"state": state},
        ).fetchone()
    return row is not None

def _to_utc(dt):
    """Converte datetime naive ou aware para UTC aware."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)

def _invalidar_cache_token():
    """Limpa o cache em RAM. Chamar em caso de 401."""
    global _CACHED_ACCESS_TOKEN, _CACHED_EXPIRES_AT
    _CACHED_ACCESS_TOKEN = None
    _CACHED_EXPIRES_AT = None

# ------------------------------------------------------------------------------
# Gerenciamento de credenciais no banco
# ------------------------------------------------------------------------------

def _get_credentials():
    """Retorna as credenciais descriptografadas (id, access_token, refresh_token, expires_at)."""
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT id, access_token, refresh_token, expires_at FROM conta_azul_credentials ORDER BY id LIMIT 1")
        ).first()
    if row:
        return {
            "id": row.id,
            "access_token": _decrypt_token(row.access_token),
            "refresh_token": _decrypt_token(row.refresh_token),
            "expires_at": row.expires_at
        }
    return None

def _save_credentials(access_token, refresh_token, expires_in):
    """Salva credenciais de forma atômica. Levanta em caso de falha.
    
    CRÍTICO: refresh_token é rotacionado pelo CA. Se o save falhar,
    o token novo está perdido E o antigo está inválido no servidor.
    """
    if not engine:
        raise RuntimeError("Engine não configurada.")

    expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)
    enc_access = _encrypt_token(access_token)
    enc_refresh = _encrypt_token(refresh_token)

    with engine.begin() as conn:
        conn.execute(
            text("""
                INSERT INTO public.conta_azul_credentials
                    (id, access_token, refresh_token, expires_at, atualizado_em)
                VALUES (1, :a, :r, :e, NOW())
                ON CONFLICT (id) DO UPDATE SET
                    access_token = EXCLUDED.access_token,
                    refresh_token = EXCLUDED.refresh_token,
                    expires_at = EXCLUDED.expires_at,
                    atualizado_em = NOW()
            """),
            {"a": enc_access, "r": enc_refresh, "e": expires_at},
        )
def _get_valid_access_token() -> str:
    """Retorna access_token válido, renovando com lock distribuído se necessário.
    
    Fluxo:
      1. Cache RAM válido? retorna (fast path)
      2. Tenta advisory lock
         a. Adquiriu → relê do banco → renova se ainda necessário → salva → libera
         b. Não adquiriu → outro processo está renovando → espera → recursão
    """
    global _CACHED_ACCESS_TOKEN, _CACHED_EXPIRES_AT
    agora = datetime.now(timezone.utc)

    # Fast path: cache em RAM válido com folga de 5 min
    exp_cache = _to_utc(_CACHED_EXPIRES_AT)
    if _CACHED_ACCESS_TOKEN and exp_cache and agora + timedelta(minutes=5) < exp_cache:
        return _CACHED_ACCESS_TOKEN

    # Caminho lento: precisa (talvez) renovar
    # Lock precisa cobrir leitura + refresh + save (tudo na MESMA conexão)
    with engine.connect() as conn:
        lock_ok = conn.execute(
            text("SELECT pg_try_advisory_lock(hashtext('ca_token_refresh'))")
        ).scalar()

        if not lock_ok:
            # Outro processo está renovando. Espera e tenta de novo.
            logger.info("Renovação em andamento em outro processo. Aguardando...")
            time.sleep(2)
            return _get_valid_access_token()

        try:
            # Relê do banco (outro processo pode ter renovado enquanto esperávamos)
            creds = _get_credentials()
            if not creds or not creds.get("access_token"):
                raise ContaAzulAuthError(
                    "Nenhuma credencial encontrada. Autorize a aplicação novamente."
                )

            exp_banco = _to_utc(creds.get("expires_at"))
            # Se ainda está válido com folga, usa e atualiza cache
            if exp_banco and agora + timedelta(minutes=2) < exp_banco:
                _CACHED_ACCESS_TOKEN = creds["access_token"]
                _CACHED_EXPIRES_AT = exp_banco
                return _CACHED_ACCESS_TOKEN

            # Precisa renovar
            logger.info("Token expirado, renovando (sob lock)...")
            refresh_token = creds.get("refresh_token")
            if not refresh_token:
                raise ContaAzulAuthError(
                    "Refresh token ausente no banco. Refaça o OAuth."
                )

            novo_access = _refresh_token(refresh_token)
            # _refresh_token já salvou as credenciais no banco se bem-sucedido
            creds_pos = _get_credentials()
            exp_pos = _to_utc(creds_pos.get("expires_at")) if creds_pos else None

            _CACHED_ACCESS_TOKEN = novo_access
            _CACHED_EXPIRES_AT = exp_pos or (agora + timedelta(hours=1))
            return _CACHED_ACCESS_TOKEN

        finally:
            try:
                conn.execute(
                    text("SELECT pg_advisory_unlock(hashtext('ca_token_refresh'))")
                )
                conn.commit()
            except Exception:
                logger.exception("Falha ao liberar advisory lock do token")


def _refresh_token(current_refresh_token: str) -> str:
    """Renova token no Conta Azul. Levanta ContaAzulAuthError em falha permanente."""
    basic_auth = base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()
    headers = {
        "Authorization": f"Basic {basic_auth}",
        "Content-Type": "application/x-www-form-urlencoded",
    }
    data = {
        "grant_type": "refresh_token",
        "refresh_token": current_refresh_token,
    }

    try:
        resp = requests.post(TOKEN_URL, headers=headers, data=data, timeout=15)
    except requests.RequestException as e:
        # Rede / timeout: transiente. Não é auth quebrada.
        logger.error(f"Erro de rede ao renovar token: {e}")
        raise

    # 400 / 401: refresh_token inválido (rotacionado por outro processo ou expirado)
    if resp.status_code == 400:
        try:
            err = resp.json()
            subtype = err.get("error_subtype", "desconhecido")
            desc = err.get("error_description", "")
        except Exception:
            subtype, desc = "desconhecido", resp.text[:300]

        logger.critical(f"Renovação CA falhou: {subtype} — {desc}")
        raise ContaAzulAuthError(f"{subtype}: {desc}")

    resp.raise_for_status()

    # 5xx / outros: transiente ou erro de configuração
    if not resp.ok:
        logger.error(
            f"Erro {resp.status_code} ao renovar token. Body: {resp.text[:500]}"
        )
        resp.raise_for_status()

    # 200 OK
    try:
        tokens = resp.json()
        access = tokens["access_token"]
        refresh = tokens["refresh_token"]
        expires_in = tokens.get("expires_in", 3600)
    except (KeyError, ValueError) as e:
        logger.critical(f"Resposta do CA malformada: {resp.text[:500]}")
        raise ContaAzulAuthError("Resposta do CA sem campos esperados.") from e

    # Persistir ANTES de retornar. Se falhar, o token novo é perdido,
    # mas pelo menos sinalizamos claramente (em vez de falhar silenciosamente).
    try:
        _save_credentials(access, refresh, expires_in)
    except Exception as e:
        logger.critical(
            f"FALHA AO PERSISTIR CREDENCIAIS ROTACIONADAS. "
            f"Refresh token novo foi perdido. OAuth manual necessário. Erro: {e}"
        )
        raise ContaAzulAuthError(
            "Não foi possível salvar credenciais renovadas. "
            "Refaça o OAuth flow."
        ) from e

    return access
# ------------------------------------------------------------------------------
# Fluxo de autorização (para a interface)
# ------------------------------------------------------------------------------

from urllib.parse import urlencode

def get_authorization_url() -> Tuple[str, str]:
    """Gera a URL de autorização salvando o state no banco."""
    state = gerar_e_salvar_state()
    logger.info(f"[OAUTH] State salvo no banco: {state[:8]}...")
    params = urlencode({
        "response_type": "code",
        "client_id": CLIENT_ID,
        "redirect_uri": REDIRECT_URI,
        "state": state,
        "scope": "openid profile aws.cognito.signin.user.admin",
    })
    url = f"{AUTH_URL}?{params}"
    logger.info(f"[OAUTH] URL gerada | state={state[:8]}... | redirect_uri={REDIRECT_URI}")
    return url, state

def exchange_code(code: str, state: str = None):
    """Troca o código de autorização por tokens e salva no banco."""
    # Verificação de state será feita na interface
    basic_auth = base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()
    headers = {
        "Authorization": f"Basic {basic_auth}",
        "Content-Type": "application/x-www-form-urlencoded"
    }
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": REDIRECT_URI
    }
    resp = requests.post(TOKEN_URL, headers=headers, data=data)
    resp.raise_for_status()
    tokens = resp.json()
    _save_credentials(tokens["access_token"], tokens["refresh_token"], tokens["expires_in"])
    logger.info("Tokens obtidos com sucesso.")

# ------------------------------------------------------------------------------
# Função de API (exemplo)
# ------------------------------------------------------------------------------

def atualizar_parcela(parcela_id: str, status: str = "QUITADO/RECEBIDO") -> dict:
    token = _get_valid_access_token()
    url = f"{API_BASE_URL}/v1/financeiro/eventos-financeiros/parcelas/{parcela_id}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json"
    }
    payload = {"status": status}
    resp = requests.patch(url, json=payload, headers=headers)
    resp.raise_for_status()
    return resp.json()

def get_credentials():
    """Retorna as credenciais descriptografadas (público)."""
    return _get_credentials()