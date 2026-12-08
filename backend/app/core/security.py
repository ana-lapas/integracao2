import os
import logging

from fastapi import Header, HTTPException
from supabase import create_client, Client

logger = logging.getLogger("auth")

_SUPABASE_URL = os.getenv("SUPABASE_URL")
_SUPABASE_KEY = os.getenv("SUPABASE_KEY")

if not _SUPABASE_URL or not _SUPABASE_KEY:
    logger.error(
        "SUPABASE_URL ou SUPABASE_KEY ausentes. "
        "Verifique o .env do backend."
    )

_supabase: Client = create_client(_SUPABASE_URL, _SUPABASE_KEY)


def require_auth(authorization: str = Header(None)) -> dict:
    """Valida o JWT do Supabase.

    Usa `supabase.auth.get_user()`, que valida ES256 (chave assimétrica,
    padrão atual) E HS256 (shared secret, legado), sem precisar saber
    qual algoritmo o token usa.
    """
    if not authorization or not authorization.startswith("Bearer "):
        logger.warning("[AUTH] Header ausente ou formato inválido")
        raise HTTPException(401, "Token ausente")

    token = authorization.replace("Bearer ", "").strip()

    try:
        response = _supabase.auth.get_user(token)
        if not response.user:
            logger.warning("[AUTH] Token sem user associado")
            raise HTTPException(401, "Token inválido")
        logger.info("[AUTH] OK | email=%s", response.user.email)
        return {"sub": response.user.id, "email": response.user.email}
    except HTTPException:
        raise
    except Exception as e:
        logger.warning("[AUTH] Token rejeitado: %s", e)
        raise HTTPException(401, "Token inválido")