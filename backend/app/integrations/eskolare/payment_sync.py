"""Orquestrador de payments: pagina a API, liga order_uid em lote, grava em lote.

Espelho de `order_sync.py` (mesmos eventos SSE, mesmo cursor incremental por
`date_updated`, mesmo formato de log). Diferenças:
- SEM `full_details` (List Payments não suporta).
- `order_uid` resolvido por página com 1 query
  (`order_number = ANY(:order_numbers)`), nunca 1 query por payment.
  Order não encontrada → order_uid NULL + `payment_order_nao_encontrado` no eskolare_log.

- `sync_payments()`        → bloqueante (cron/CLI), devolve as stats finais.
- `sync_payments_stream()` → SSE para a UI (progresso por página).
"""
import logging
import time
from collections.abc import Iterator
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from app.database import SessionLocal
from .client import EskolareClient
from .customer_sync import MAX_PAGES, RATE_LIMIT_SLEEP, _sse, mensagem_erro
from .order_sync import CURSOR_MARGEM, _filtrar_pelo_cursor
from .order_sync import _gravar_checkpoint as _gravar_checkpoint_generico
from .order_sync import _ler_checkpoint as _ler_checkpoint_generico
from .payments import _sem_sensiveis, religar_orfaos, upsert_payments
from .settings import EskolareSettings
from .utils import log_erro

PAGE_SIZE = 50   # pedidos/pagamentos vêm com JSON grande (groups, payments): páginas menores, menos memória

logger = logging.getLogger("eskolare.payment_sync")

PAYMENTS_PATH = "payments/"    # sem prefixo: o client já adiciona
FUNC_NAME = "eskolare_payments"


# --- checkpoint (mesma lógica de orders, outro func_name) -------------------------
def _ler_checkpoint() -> datetime | None:
    return _ler_checkpoint_generico(FUNC_NAME)


def _gravar_checkpoint(inicio: datetime) -> None:
    _gravar_checkpoint_generico(inicio, FUNC_NAME)


# --- lookup order_uid em lote ---------------------------------------------------------
def _buscar_order_uids(order_numbers: list[str]) -> dict[str, str]:
    """order_number → eskolare_orders.eskolare_uid, com 1 query para a página inteira."""
    numeros = sorted({n for n in order_numbers if n})
    if not numeros:
        return {}
    with SessionLocal() as s:
        rows = s.execute(
            text("SELECT order_number, eskolare_uid FROM public.eskolare_orders "
                 "WHERE order_number = ANY(:order_numbers)"),
            {"order_numbers": numeros},
        ).all()
    return {numero: str(uid) for numero, uid in rows}


def _registrar_orders_nao_encontradas(payments: list[dict], order_uids: dict[str, str]) -> int:
    """Loga cada payment cujo order_number não existe em eskolare_orders.

    Caso esperado só se o sync de orders estiver atrasado: o payment é gravado
    mesmo assim (order_uid NULL) e é religado quando a order chegar (religar_orfaos).
    """
    sem_order = [p for p in payments if p.get("uid") and p.get("order_number") not in order_uids]
    for p in sem_order:
        logger.warning("[sync_payments] order não encontrada: payment=%s order_number=%s",
                       p.get("code") or p.get("uid"), p.get("order_number"))
        log_erro("payment_order_nao_encontrado", "payment", p.get("uid"), _sem_sensiveis(p))
    return len(sem_order)


# --- núcleo ----------------------------------------------------------------------
def _processar_pagina(results: list[dict[str, Any]], stats: dict) -> None:
    """Lookup em lote + UPSERT da página em lote. Erro individual não aborta o lote."""
    stats["total"] += len(results)
    try:
        order_uids = _buscar_order_uids([p.get("order_number") for p in results])
        stats["sem_order"] += _registrar_orders_nao_encontradas(results, order_uids)
        inseridos, erros = upsert_payments(results, order_uids)
    except Exception:   # falha inesperada fora do repo: conta a página como erro e segue
        logger.exception("[sync_payments] falha ao gravar página (%d payments)", len(results))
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
    stats = {"total": 0, "inseridos": 0, "erros": 0, "sem_order": 0}
    settings = EskolareSettings()
    checkpoint = _ler_checkpoint()
    cursor = checkpoint - CURSOR_MARGEM if checkpoint else None
    logger.info(
        "[sync_payments] iniciando env=%s site=%s modo=%s cursor=%s page_size=%d max_pages=%d",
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
                "ordering": "-date_updated",      # mais recentes primeiro (cursor)
                "limit": PAGE_SIZE,
                "offset": offset,
                "site": settings.institution_slug,  # slug do SELLER
            }
            t_api = time.perf_counter()
            data = client.get(PAYMENTS_PATH, params=params) or {}
            api_ms = (time.perf_counter() - t_api) * 1000

            if total_estimado is None:          # 1ª página traz o 'count'
                total_estimado = data.get("count", 0)
                logger.info("[sync_payments] API informou count=%d", total_estimado)
                yield {"status": "started", "total_estimado": total_estimado}

            results = data.get("results", [])
            if not results:
                logger.info("[sync_payments] página vazia em offset=%d; encerrando", offset)
                break
            novos, cursor_atingido = _filtrar_pelo_cursor(results, cursor)

            t_db = time.perf_counter()
            _processar_pagina(novos, stats)
            db_ms = (time.perf_counter() - t_db) * 1000
            page += 1
            offset += len(results)

            logger.info(
                "[sync_payments] pagina=%d recebidos=%d novos=%d total_parcial=%d/%d inseridos=%d erros=%d sem_order=%d api_ms=%d db_ms=%d",
                page, len(results), len(novos), stats["total"], total_estimado,
                stats["inseridos"], stats["erros"], stats["sem_order"], api_ms, db_ms,
            )
            yield {"status": "progress", "page": page, "total_so_far": stats["total"],
                   "total_estimado": total_estimado,
                   "inseridos": stats["inseridos"], "erros": stats["erros"]}
            if cursor_atingido:
                logger.info("[sync_payments] cursor atingido na página %d; o restante já está sincronizado", page)
                break
            if not data.get("next"):
                break
        else:
            logger.warning("[sync_payments] MAX_PAGES=%d atingido; sync incompleto", MAX_PAGES)

    religar_orfaos()   # órfãos antigos cuja order já existe (o upsert só liga os da página)
    _gravar_checkpoint(inicio)
    final = {"total": stats["total"], "inseridos": stats["inseridos"], "erros": stats["erros"],
             "sem_order": stats["sem_order"], "duracao_s": round(time.time() - t0, 2)}
    logger.info("[sync_payments] concluído total=%d inseridos=%d erros=%d sem_order=%d duracao_s=%.2f",
                final["total"], final["inseridos"], final["erros"], final["sem_order"], final["duracao_s"])
    yield {"status": "done", **final}


# --- pontos de entrada --------------------------------------------------------------
def sync_payments() -> dict:
    """Sync bloqueante (cron/CLI). Retorna {total, inseridos, erros, sem_order, duracao_s}."""
    final: dict = {}
    for evento in _sync_eventos():
        final = evento
    final.pop("status", None)
    return final


def sync_payments_stream() -> Iterator[str]:
    """Gera eventos SSE (`data: {...}\\n\\n`) conforme processa cada página."""
    try:
        for evento in _sync_eventos():
            yield _sse(evento)
    except GeneratorExit:   # browser fechou a aba/cancelou: o sync para aqui
        logger.warning("[sync_payments] cliente desconectou; sync interrompido")
        raise
    except Exception as exc:
        logger.exception("[sync_payments] falha fatal")
        yield _sse({"status": "error", "message": mensagem_erro(exc)})
