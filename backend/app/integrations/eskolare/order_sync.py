"""Orquestrador de orders: pagina a API, grava em lote, avança o cursor.

Espelho de `customer_sync.py` (mesmos eventos SSE e mesmo formato de log).
Diferença: cursor INCREMENTAL por `date_updated`. A API é lida em ordem
decrescente (`ordering=-date_updated`) e o sync para na primeira order mais
antiga que o último checkpoint — não reprocessa as 593 orders a cada sync.

- `sync_orders()`        → bloqueante (cron/CLI), devolve as stats finais.
- `sync_orders_stream()` → SSE para a UI (progresso por página).
"""
import logging
import time
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from app.database import SessionLocal
from .client import EskolareClient
from .customer_sync import MAX_PAGES, RATE_LIMIT_SLEEP, _sse, mensagem_erro
from .orders import upsert_orders
from .payments import religar_orfaos
from .settings import EskolareSettings
from .utils import como_utc

PAGE_SIZE = 50   # pedidos/pagamentos vêm com JSON grande (groups, payments): páginas menores, menos memória

logger = logging.getLogger("eskolare.order_sync")

ORDERS_PATH = "orders/"        # sem prefixo: o client já adiciona
FUNC_NAME = "eskolare_orders"
# Margem para diferença de relógio Eskolare ↔ nosso servidor. Reprocessar
# alguns minutos é inofensivo (UPSERT idempotente); perder uma order não.
CURSOR_MARGEM = timedelta(minutes=5)


# --- cursor ----------------------------------------------------------------------
def _data(valor: str | None) -> datetime | None:
    """ISO-8601 da API ("2026-08-10T12:51:42.264108-03:00") → datetime aware."""
    try:
        return como_utc(datetime.fromisoformat(valor)) if valor else None
    except ValueError:
        return None


def _filtrar_pelo_cursor(results: list[dict], cursor: datetime | None) -> tuple[list[dict], bool]:
    """Separa as orders novas. Retorna (novas, cursor_atingido).

    Como a API vem em ordem decrescente de date_updated, a 1ª order mais
    antiga que o cursor significa que o resto (desta e das próximas páginas)
    já foi sincronizado. Order sem date_updated é tratada como nova.
    """
    if cursor is None:
        return results, False
    novas = []
    for raw in results:
        atualizado = _data(raw.get("date_updated"))
        if atualizado is not None and atualizado < cursor:
            return novas, True
        novas.append(raw)
    return novas, False


def _ler_checkpoint(func_name: str = FUNC_NAME) -> datetime | None:
    with SessionLocal() as s:
        valor = s.execute(
            text("SELECT last_sync_timestamp FROM sync_checkpoint WHERE func_name = :f"),
            {"f": func_name},
        ).scalar()
    return como_utc(valor)


def _gravar_checkpoint(inicio: datetime, func_name: str = FUNC_NAME) -> None:
    """Grava o horário de INÍCIO do sync (não o do fim): uma order alterada
    durante o sync tem date_updated >= início e entra no próximo."""
    with SessionLocal() as s:
        s.execute(
            text("""
                INSERT INTO sync_checkpoint (func_name, last_sync_timestamp, updated_at)
                VALUES (:f, :ts, NOW())
                ON CONFLICT (func_name) DO UPDATE SET
                    last_sync_timestamp = EXCLUDED.last_sync_timestamp,
                    updated_at = NOW()
            """),
            # coluna é timestamp SEM fuso → grava UTC naive (mesma convenção do NOW() do banco)
            {"f": func_name, "ts": inicio.astimezone(timezone.utc).replace(tzinfo=None)},
        )
        s.commit()


# --- núcleo ----------------------------------------------------------------------
def _processar_pagina(results: list[dict[str, Any]], stats: dict, site_slug: str | None) -> None:
    """UPSERT da página em lote. Erro individual não aborta o lote."""
    stats["total"] += len(results)
    try:
        inseridos, erros = upsert_orders(results, site_slug_padrao=site_slug)
        # Payment sincronizado antes desta order: liga agora (senão fica órfão e não é enviado)
        religar_orfaos([o["order_number"] for o in results if o.get("order_number")])
    except Exception:   # falha inesperada fora do repo: conta a página como erro e segue
        logger.exception("[sync_orders] falha ao gravar página (%d orders)", len(results))
        inseridos, erros = 0, len(results)
    stats["inseridos"] += inseridos
    stats["erros"] += erros


def _sync_eventos() -> Iterator[dict]:
    """Executa o sync e emite eventos starting → started → progress* → done.

    Exceções fatais (auth, rede, API) sobem para quem consome.
    O checkpoint só avança se o sync chegar ao fim.
    """
    t0 = time.time()
    inicio = datetime.now(timezone.utc)
    stats = {"total": 0, "inseridos": 0, "erros": 0}
    settings = EskolareSettings()
    checkpoint = _ler_checkpoint()
    cursor = checkpoint - CURSOR_MARGEM if checkpoint else None
    logger.info(
        "[sync_orders] iniciando env=%s site=%s modo=%s cursor=%s page_size=%d max_pages=%d",
        settings.env, settings.institution_slug, "incremental" if cursor else "completo",
        cursor.isoformat() if cursor else "-", PAGE_SIZE, MAX_PAGES,
    )
    yield {"status": "starting"}

    with EskolareClient(settings) as client:
        offset, page, total_estimado = 0, 0, None
        while page < MAX_PAGES:
            if page:
                time.sleep(RATE_LIMIT_SLEEP)   # rate limit entre páginas
            params = {
                "full_details": "true",           # sem isto não vêm groups/payments/cycle
                "ordering": "-date_updated",      # mais recentes primeiro (cursor)
                "limit": PAGE_SIZE,
                "offset": offset,
                "site": settings.institution_slug,  # slug do SELLER
            }
            t_api = time.perf_counter()
            data = client.get(ORDERS_PATH, params=params) or {}
            api_ms = (time.perf_counter() - t_api) * 1000

            if total_estimado is None:          # 1ª página traz o 'count'
                total_estimado = data.get("count", 0)
                logger.info("[sync_orders] API informou count=%d", total_estimado)
                yield {"status": "started", "total_estimado": total_estimado}

            results = data.get("results", [])
            if not results:
                logger.info("[sync_orders] página vazia em offset=%d; encerrando", offset)
                break
            novas, cursor_atingido = _filtrar_pelo_cursor(results, cursor)

            t_db = time.perf_counter()
            _processar_pagina(novas, stats, settings.institution_slug)
            db_ms = (time.perf_counter() - t_db) * 1000
            page += 1
            offset += len(results)

            logger.info(
                "[sync_orders] pagina=%d recebidos=%d novos=%d total_parcial=%d/%d inseridos=%d erros=%d api_ms=%d db_ms=%d",
                page, len(results), len(novas), stats["total"], total_estimado,
                stats["inseridos"], stats["erros"], api_ms, db_ms,
            )
            yield {"status": "progress", "page": page, "total_so_far": stats["total"],
                   "total_estimado": total_estimado,
                   "inseridos": stats["inseridos"], "erros": stats["erros"]}
            if cursor_atingido:
                logger.info("[sync_orders] cursor atingido na página %d; o restante já está sincronizado", page)
                break
            if not data.get("next"):
                break
        else:
            logger.warning("[sync_orders] MAX_PAGES=%d atingido; sync incompleto", MAX_PAGES)

    _gravar_checkpoint(inicio)
    final = {**stats, "duracao_s": round(time.time() - t0, 2)}
    logger.info("[sync_orders] concluído total=%d inseridos=%d erros=%d duracao_s=%.2f",
                final["total"], final["inseridos"], final["erros"], final["duracao_s"])
    yield {"status": "done", **final}


# --- pontos de entrada --------------------------------------------------------------
def sync_orders() -> dict:
    """Sync bloqueante (cron/CLI). Retorna {total, inseridos, erros, duracao_s}."""
    final: dict = {}
    for evento in _sync_eventos():
        final = evento
    final.pop("status", None)
    return final


def sync_orders_stream() -> Iterator[str]:
    """Gera eventos SSE (`data: {...}\\n\\n`) conforme processa cada página."""
    try:
        for evento in _sync_eventos():
            yield _sse(evento)
    except GeneratorExit:   # browser fechou a aba/cancelou: o sync para aqui
        logger.warning("[sync_orders] cliente desconectou; sync interrompido")
        raise
    except Exception as exc:
        logger.exception("[sync_orders] falha fatal")
        yield _sse({"status": "error", "message": mensagem_erro(exc)})
