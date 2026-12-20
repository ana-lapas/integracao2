"""Orquestrador: pagina customers, chama o repo, atualiza checkpoint.

Um único gerador (`_sync_eventos`) faz o trabalho e emite eventos (dicts).
Os dois pontos de entrada só mudam a forma de consumir:
- `sync_customers()`        → bloqueante, devolve as stats finais (cron/CLI).
- `sync_customers_stream()` → formata cada evento como SSE (UI com progresso).
"""
import json
import logging
import os
import time
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from typing import Any

from psycopg.errors import UndefinedColumn, UndefinedTable
from sqlalchemy import text

from app.core.logging import rid_atual
from app.database import SessionLocal
from .client import EskolareClient
from .customers import upsert_customers
from .exceptions import EskolareAuthError, EskolareError
from .settings import EskolareSettings
from .utils import como_utc

logger = logging.getLogger("eskolare.customer_sync")

RATE_LIMIT_SLEEP = float(os.getenv("ESKOLARE_RATE_LIMIT_SLEEP", "0.2"))
MAX_PAGES = int(os.getenv("ESKOLARE_MAX_PAGES", "50"))
PAGE_SIZE = 100
CUSTOMERS_PATH = "accounts/customers/"   # sem prefixo: o client já adiciona
FUNC_NAME = "eskolare_customers"


# --- núcleo -----------------------------------------------------------------
def _processar_pagina(results: list[dict[str, Any]], stats: dict) -> None:
    """UPSERT da página em lote. Erro individual não aborta o lote."""
    stats["total"] += len(results)
    try:
        inseridos, erros = upsert_customers(results)
    except Exception:   # falha inesperada fora do repo: conta a página como erro e segue
        logger.exception("[sync_customers] falha ao gravar página (%d customers)", len(results))
        inseridos, erros = 0, len(results)
    stats["inseridos"] += inseridos
    stats["erros"] += erros


def _sync_eventos() -> Iterator[dict]:
    """Executa o sync e emite eventos starting → started → progress* → done.

    Exceções fatais (auth, rede, API) sobem para quem consome.
    O checkpoint só avança se o sync chegar ao fim.
    """
    t0 = time.time()
    stats = {"total": 0, "inseridos": 0, "erros": 0}
    settings = EskolareSettings()
    logger.info("[sync_customers] iniciando env=%s slug=%s page_size=%d max_pages=%d",
                settings.env, settings.institution_slug, PAGE_SIZE, MAX_PAGES)
    yield {"status": "starting"}

    with EskolareClient(settings) as client:
        offset, page, total_estimado = 0, 0, None
        while page < MAX_PAGES:
            if page:
                time.sleep(RATE_LIMIT_SLEEP)   # rate limit entre páginas
            t_api = time.perf_counter()
            data = client.get(CUSTOMERS_PATH, params={"limit": PAGE_SIZE, "offset": offset}) or {}
            api_ms = (time.perf_counter() - t_api) * 1000

            if total_estimado is None:         # 1ª página traz o 'count'
                total_estimado = data.get("count", 0)
                logger.info("[sync_customers] API informou count=%d", total_estimado)
                yield {"status": "started", "total_estimado": total_estimado}

            results = data.get("results", [])
            if not results:
                logger.info("[sync_customers] página vazia em offset=%d; encerrando", offset)
                break
            t_db = time.perf_counter()
            _processar_pagina(results, stats)
            db_ms = (time.perf_counter() - t_db) * 1000
            page += 1
            offset += len(results)

            logger.info(
                "[sync_customers] pagina=%d recebidos=%d total_parcial=%d/%d inseridos=%d erros=%d api_ms=%d db_ms=%d",
                page, len(results), stats["total"], total_estimado,
                stats["inseridos"], stats["erros"], api_ms, db_ms,
            )
            yield {"status": "progress", "page": page, "total_so_far": stats["total"],
                   "total_estimado": total_estimado,
                   "inseridos": stats["inseridos"], "erros": stats["erros"]}
            if not data.get("next"):
                break
        else:
            logger.warning("[sync_customers] MAX_PAGES=%d atingido; sync incompleto", MAX_PAGES)

    _atualizar_checkpoint()
    final = {**stats, "duracao_s": round(time.time() - t0, 2)}
    logger.info("[sync_customers] concluído total=%d inseridos=%d erros=%d duracao_s=%.2f",
                final["total"], final["inseridos"], final["erros"], final["duracao_s"])
    yield {"status": "done", **final}


# --- pontos de entrada --------------------------------------------------------
def sync_customers() -> dict:
    """Sync bloqueante. Retorna {total, inseridos, erros, duracao_s}."""
    final: dict = {}
    for evento in _sync_eventos():
        final = evento
    final.pop("status", None)
    return final


def sync_customers_stream() -> Iterator[str]:
    """Gera eventos SSE (`data: {...}\\n\\n`) conforme processa cada página."""
    try:
        for evento in _sync_eventos():
            yield _sse(evento)
    except GeneratorExit:   # browser fechou a aba/cancelou: o sync para aqui
        logger.warning("[sync_customers] cliente desconectou; sync interrompido")
        raise
    except Exception as exc:
        logger.exception("[sync_customers] falha fatal")
        yield _sse({"status": "error", "message": mensagem_erro(exc)})


def _sse(evento: dict) -> str:
    return f"data: {json.dumps(evento, ensure_ascii=False)}\n\n"


def mensagem_erro(exc: Exception) -> str:
    """Mensagem segura para o cliente: diz O QUE falhou e o rid do log, sem trace, SQL nem valores."""
    if isinstance(exc, EskolareAuthError):
        return "Token da Eskolare recusado. Verifique a configuração do backend."
    if isinstance(exc, EskolareError):
        return str(exc)
    if getattr(exc, "mensagem_publica", None):   # exceção que já traz texto seguro (ex.: banco desatualizado)
        return exc.mensagem_publica
    causa = getattr(exc, "orig", None)   # erro do driver por trás do SQLAlchemy
    if isinstance(causa, (UndefinedColumn, UndefinedTable)):
        # Só o nome da coluna/tabela (diag.message_primary), nunca o SQL
        return (f"Banco desatualizado ({causa.diag.message_primary}). "
                "Rode a migração mais recente de backend/migrations no Supabase.")
    rid = rid_atual.get()
    sufixo = f" Código para o suporte: rid={rid}" if rid else " Consulte os logs do servidor."
    return f"Erro interno no sync ({type(exc).__name__}).{sufixo}"


# --- checkpoint -------------------------------------------------------------
def verificar_sync_velho(limite_horas: int = 6) -> bool:
    """True se o último sync foi há mais de `limite_horas`."""
    with SessionLocal() as s:
        row = s.execute(
            text("SELECT last_sync_timestamp FROM sync_checkpoint WHERE func_name = :f"),
            {"f": FUNC_NAME},
        ).first()
    if not row or not row.last_sync_timestamp:
        return True
    # coluna é timestamp SEM fuso: comparar naive com aware dava TypeError (500 no /sync/health)
    diff = datetime.now(timezone.utc) - como_utc(row.last_sync_timestamp)
    return diff > timedelta(hours=limite_horas)


def _atualizar_checkpoint() -> None:
    with SessionLocal() as s:
        s.execute(
            text("""
                INSERT INTO sync_checkpoint (func_name, last_sync_timestamp, updated_at)
                VALUES (:f, NOW(), NOW())
                ON CONFLICT (func_name) DO UPDATE SET
                    last_sync_timestamp = NOW(),
                    updated_at = NOW()
            """),
            {"f": FUNC_NAME},
        )
        s.commit()
