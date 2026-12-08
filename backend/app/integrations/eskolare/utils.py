"""Normalizadores de campos da API Eskolare + persistência compartilhada."""
import json
import logging
from collections.abc import Callable
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import TextClause, text

from app.database import SessionLocal

logger = logging.getLogger("eskolare.utils")


def normalizar_phone(raw: str | None) -> str | None:
    """Normaliza telefone para DDD + número (sem +55, sem máscara).

    "5511999990000"  → "11999990000"
    "+5511999990000" → "11999990000"
    "(11) 99999-0000" → "11999990000"
    None / ""         → None
    """
    if not raw:
        return None
    digits = "".join(c for c in str(raw) if c.isdigit())
    if len(digits) == 13 and digits.startswith("55"):
        digits = digits[2:]
    return digits if len(digits) in (10, 11) else None


def normalizar_cpf(raw: str | None) -> str | None:
    """Remove máscara; retorna 11 dígitos ou None."""
    if not raw:
        return None
    digits = "".join(c for c in str(raw) if c.isdigit())
    return digits if len(digits) == 11 else None


def normalizar_email(raw: str | None) -> str | None:
    """strip + lower; "" vira None."""
    if not raw:
        return None
    valor = str(raw).strip().lower()
    return valor or None


def full_name(first: str | None, last: str | None) -> str | None:
    """Concatena first + last; None se ambos vazios."""
    partes = [p.strip() for p in (first, last) if p and p.strip()]
    return " ".join(partes) or None

# --- Persistência compartilhada pelos repositórios (customers, orders, ...) ---

LogErroFn = Callable[..., None]


def log_erro(servico: str, entidade: str, entidade_uid: str | None, payload: dict,
             resposta_erro: str | None = None) -> None:
    """Grava erro em eskolare_log. Nunca levanta (não aborta o lote)."""
    try:
        with SessionLocal() as session:
            session.execute(
                text("""
                    INSERT INTO eskolare_log
                        (servico, entidade, entidade_uid, severidade, payload_enviado, resposta_erro)
                    VALUES (:s, :ent, :uid, 'WARNING', cast(:p AS jsonb), :e)
                """),
                {"s": servico, "ent": entidade, "uid": entidade_uid,
                 "p": json.dumps(payload, default=str), "e": (resposta_erro or "")[:2000] or None},
            )
            session.commit()
    except Exception:
        logger.exception("Falha ao gravar eskolare_log")


def gravar_lote(
    sql: TextClause,
    params_list: list[dict[str, Any]],
    *,
    entidade: str,
    session_factory: Callable[[], Any],
    log_erro_fn: LogErroFn,
    uid_key: str = "uid",
) -> tuple[int, int]:
    """UPSERT de uma página inteira. Retorna (inseridos, erros).

    Caminho rápido: 1 transação com executemany (banco remoto, ~250 ms por
    round-trip; commit por linha deixava o sync em ~0,7 s/registro).
    Se o lote falhar, refaz linha a linha para isolar o registro ruim
    — erro individual nunca aborta o lote.

    `session_factory`/`log_erro_fn` são injetados pelo repositório (mantém
    os patches dos testes de cada módulo funcionando).
    """
    if not params_list:
        return 0, 0
    try:
        with session_factory() as session:
            session.execute(sql, params_list)
            session.commit()
        return len(params_list), 0
    except Exception:
        logger.exception("Lote de %d %s falhou; refazendo linha a linha", len(params_list), entidade)

    inseridos = erros = 0
    for params in params_list:
        try:
            with session_factory() as session:
                session.execute(sql, params)
                session.commit()
            inseridos += 1
        except Exception as exc:
            logger.error("%s uid=%s falhou: %s", entidade, params.get(uid_key), exc)
            log_erro_fn(f"{entidade}_upsert_falhou", params.get(uid_key), params, resposta_erro=str(exc))
            erros += 1
    return inseridos, erros


def como_utc(dt: datetime | None) -> datetime | None:
    """datetime naive (ex.: sync_checkpoint.last_sync_timestamp, que é
    `timestamp WITHOUT time zone` gravado em UTC) → aware em UTC."""
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def decimal_ou_none(valor: Any) -> Decimal | None:
    """Valores monetários/taxas da API vêm como string ("94.80") → Decimal; vazio/inválido → None."""
    if valor in (None, ""):
        return None
    try:
        return Decimal(str(valor))
    except (InvalidOperation, ValueError):
        return None


def int_ou_none(valor: Any) -> int | None:
    """"2026" / 3 → int; vazio/inválido → None."""
    try:
        return int(str(valor).strip())
    except (TypeError, ValueError):
        return None
