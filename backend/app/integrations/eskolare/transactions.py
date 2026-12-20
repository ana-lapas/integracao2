"""Transações financeiras da Eskolare → eskolare_transactions → eskolare_batches (RN-14).

Fluxo: grava as transações da página (ON CONFLICT), recalcula as parcelas tocadas e, no fim,
reavalia o que pode ir para a baixa (services/baixas/fila.py). O marcador incremental só avança
se o sync chegar ao fim.

PCI/LGPD: `funding_instrument` (cartão) e os dados bancários/comprovante do saque NUNCA são lidos.
"""
import logging
import time
from collections import defaultdict
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from app.database import SessionLocal
from app.services.baixas import fila, regras
from .client import EskolareClient
from .customer_sync import _sse, mensagem_erro
from .settings import EskolareSettings
from .utils import gravar_lote, log_erro

logger = logging.getLogger("eskolare.transactions")

PATH = "financial/transactions/"     # sem prefixo: o client já adiciona
PAGE_SIZE = 100
FUNC_NAME = "eskolare_transactions"
SOBREPOSICAO = timedelta(minutes=10)   # margem contra relógios e páginas que mudam durante o sync
DESDE_SEMPRE = datetime(2020, 1, 1, tzinfo=timezone(timedelta(hours=-3)))

_UPSERT = text("""
    INSERT INTO public.eskolare_transactions (
        eskolare_uid, batch_uid, batch_number, installment, payment_uid, payment_code, order_number,
        event, type, status, amount, date, withdrawal_uid, withdrawal_code, withdrawal_date, date_created, date_updated
    ) VALUES (
        :uid, :batch_uid, :batch_number, :installment, :payment_uid, :payment_code, :order_number,
        :event, :type, :status, :amount, :date, :withdrawal_uid, :withdrawal_code, :withdrawal_date, :date_created, :date_updated
    )
    ON CONFLICT (eskolare_uid) DO UPDATE SET
        status = EXCLUDED.status, amount = EXCLUDED.amount, date = EXCLUDED.date,
        withdrawal_uid = EXCLUDED.withdrawal_uid, withdrawal_code = EXCLUDED.withdrawal_code,
        withdrawal_date = EXCLUDED.withdrawal_date, installment = EXCLUDED.installment,
        date_updated = EXCLUDED.date_updated, sincronizado_em = NOW()
""")

# Valores e status vêm das transações; os campos conta_azul_* e status_envio são do worker
_UPSERT_BATCH = text("""
    INSERT INTO public.eskolare_batches (
        eskolare_uid, installment, batch_number, payment_uid, payment_code, order_number, batch_status, tem_chargeback,
        gross_amount, commission_amount, anticipation_amount, net_amount, data_liquidacao, withdrawal_code, data_saque
    ) VALUES (
        :batch_uid, :installment, :batch_number, :payment_uid, :payment_code, :order_number, :batch_status, :tem_chargeback,
        :gross, :commission, :anticipation, :net, :data_liquidacao, :withdrawal_code, :data_saque
    )
    ON CONFLICT (eskolare_uid, installment) DO UPDATE SET
        batch_status = EXCLUDED.batch_status, tem_chargeback = EXCLUDED.tem_chargeback,
        gross_amount = EXCLUDED.gross_amount, commission_amount = EXCLUDED.commission_amount,
        anticipation_amount = EXCLUDED.anticipation_amount, net_amount = EXCLUDED.net_amount,
        data_liquidacao = EXCLUDED.data_liquidacao, withdrawal_code = EXCLUDED.withdrawal_code,
        data_saque = EXCLUDED.data_saque, atualizado_em = NOW()
""")


def _log_erro(servico: str, uid: str | None, payload: dict, resposta_erro: str | None = None) -> None:
    log_erro(servico, "transaction", uid, payload, resposta_erro)


def montar_params(raw: dict[str, Any]) -> dict[str, Any] | None:
    """Dict da API → colunas. Lista fechada de campos: cartão e conta bancária nunca passam."""
    if not raw.get("uid") or not raw.get("date_updated"):
        _log_erro("transaction_invalida", raw.get("uid"), {"uid": raw.get("uid"), "event": raw.get("event")})
        return None
    batch = raw.get("batch") or {}
    payment = batch.get("payment") or {}
    saque = raw.get("withdrawal") or {}
    return {
        "uid": raw["uid"], "batch_uid": batch.get("uid"), "batch_number": batch.get("batch_number"),
        "installment": raw.get("installment") if batch else None,
        "payment_uid": payment.get("uid"), "payment_code": payment.get("code"),
        "order_number": (payment.get("order") or {}).get("order_number"),
        "event": raw.get("event"), "type": raw.get("type"), "status": raw.get("status"),
        "amount": raw.get("amount"), "date": raw.get("date"),
        "withdrawal_uid": saque.get("uid"), "withdrawal_code": saque.get("code"),
        "withdrawal_date": saque.get("date_completed"),
        "date_created": raw.get("date_created"), "date_updated": raw["date_updated"],
    }


def recalcular_batches(chaves: set[tuple[str, int]], session=None) -> int:
    """Refaz os agregados das parcelas tocadas, a partir de TODAS as transações delas.

    Com `session`, roda dentro da transação de quem chamou (a página) e NÃO faz commit:
    transações e parcelas da página entram juntas ou nenhuma entra.
    """
    if not chaves:
        return 0
    if session is None:
        with SessionLocal() as s:
            n = recalcular_batches(chaves, s)
            s.commit()
        return n
    rows = session.execute(text("""
        SELECT batch_uid::text AS batch_uid, installment, batch_number, payment_uid::text AS payment_uid,
               payment_code, order_number, event, status, amount, date, withdrawal_code, withdrawal_date
        FROM public.eskolare_transactions WHERE batch_uid = ANY(CAST(:b AS uuid[]))
    """), {"b": list({b for b, _ in chaves})}).mappings().all()
    grupos: dict[tuple[str, int], list[dict]] = defaultdict(list)
    for r in rows:
        grupos[(r["batch_uid"], r["installment"])].append(dict(r))
    params = []
    for (batch_uid, inst), txs in grupos.items():
        if (batch_uid, inst) not in chaves or inst is None:
            continue
        p = regras.agregar(txs)
        t = txs[0]
        params.append({"batch_uid": batch_uid, "installment": inst, "batch_number": t["batch_number"],
                       "payment_uid": t["payment_uid"], "payment_code": t["payment_code"],
                       "order_number": t["order_number"], "batch_status": p.batch_status,
                       "tem_chargeback": p.tem_chargeback, "gross": p.gross, "commission": p.commission,
                       "anticipation": p.anticipation, "net": p.net, "data_liquidacao": p.data_liquidacao,
                       "withdrawal_code": p.withdrawal_code, "data_saque": p.data_saque})
    if params:
        session.execute(_UPSERT_BATCH, params)
    return len(params)


def _gravar_pagina(validos: list[dict]) -> tuple[int, int, int]:
    """Transações + parcelas da página numa transação só (CLAUDE.md). Retorna (gravadas, erros, parcelas).

    Se a página falhar, nada dela fica gravado (rollback) e ela é refeita linha a linha
    para isolar o registro ruim (gravar_lote); as parcelas são recalculadas depois.
    """
    chaves = {(p["batch_uid"], p["installment"]) for p in validos if p["batch_uid"]}
    try:
        with SessionLocal() as s:
            if validos:
                s.execute(_UPSERT, validos)
            parcelas = recalcular_batches(chaves, s)   # vê as linhas acima: mesma transação
            s.commit()
        return len(validos), 0, parcelas
    except Exception:
        logger.exception("[sync_tx] página de %d transações falhou (rollback); refazendo linha a linha", len(validos))
    ok, erros = gravar_lote(_UPSERT, validos, entidade="transaction", session_factory=SessionLocal, log_erro_fn=_log_erro)
    return ok, erros, recalcular_batches(chaves)


def compute_watermark() -> datetime:
    """Último `date_updated` visto num sync COMPLETO − 10 min. Sem histórico: desde 2020."""
    with SessionLocal() as s:
        row = s.execute(text("SELECT last_sync_timestamp FROM sync_checkpoint WHERE func_name = :f"),
                        {"f": FUNC_NAME}).first()
    if not row or not row.last_sync_timestamp:
        return DESDE_SEMPRE
    ultimo = row.last_sync_timestamp
    ultimo = ultimo if ultimo.tzinfo else ultimo.replace(tzinfo=timezone.utc)   # coluna sem fuso, gravada em UTC
    return ultimo - SOBREPOSICAO


def _gravar_watermark() -> None:
    with SessionLocal() as s:
        s.execute(text("""
            INSERT INTO sync_checkpoint (func_name, last_sync_timestamp, updated_at)
            SELECT :f, (MAX(date_updated) AT TIME ZONE 'UTC'), NOW() FROM public.eskolare_transactions
            ON CONFLICT (func_name) DO UPDATE SET last_sync_timestamp = EXCLUDED.last_sync_timestamp, updated_at = NOW()
        """), {"f": FUNC_NAME})
        s.commit()


def _sync_eventos() -> Iterator[dict]:
    """starting → started → progress (por página) → done. Exceções fatais sobem."""
    if not fila.schema_pronto():   # antes de baixar ~6 mil registros que não teriam onde gravar
        raise fila.SchemaDesatualizadoError(fila.MSG_SCHEMA)
    t0 = time.time()
    stats = {"total": 0, "inseridos": 0, "erros": 0, "parcelas": 0}
    desde = compute_watermark()
    logger.info("[sync_tx] desde=%s", desde.isoformat())
    yield {"status": "starting"}
    with EskolareClient(EskolareSettings()) as client:
        url, params, pagina, total = PATH, {"date_updated_after": desde.isoformat(), "limit": PAGE_SIZE}, 0, None
        while url:
            data = client.get(url, params=params) or {}
            if total is None:
                total = data.get("count", 0)
                yield {"status": "started", "total_estimado": total}
            raws = data.get("results", [])
            validos = [p for p in map(montar_params, raws) if p]
            ok, erros, parcelas = _gravar_pagina(validos)
            stats["total"] += len(raws); stats["inseridos"] += ok; stats["erros"] += erros + len(raws) - len(validos)
            stats["parcelas"] += parcelas
            pagina += 1
            logger.info("[sync_tx] página %d: %d/%s transações, %d gravadas, %d parcelas",
                        pagina, stats["total"], total, ok, parcelas)
            yield {"status": "progress", "page": pagina, "total_so_far": stats["total"], "total_estimado": total,
                   "inseridos": stats["inseridos"], "erros": stats["erros"]}
            url, params = data.get("next"), None   # seguir `next` até null (nunca calcular por count)
            if url:
                client._ensure_same_host(url)
    _gravar_watermark()
    stats |= fila.reavaliar()   # parcelas que mudaram de status → baixa, espera ou revisão (limpa o cache da conciliação)
    final = {**stats, "duracao_s": round(time.time() - t0, 2)}
    logger.info("[sync_tx] concluído %s", final)
    yield {"status": "done", **final}


def sync_transactions() -> dict:
    final: dict = {}
    for evento in _sync_eventos():
        final = evento
    final.pop("status", None)
    return final


def sync_transactions_stream() -> Iterator[str]:
    try:
        for evento in _sync_eventos():
            yield _sse(evento)
    except GeneratorExit:
        logger.warning("[sync_tx] cliente desconectou; sync interrompido (o marcador não avançou)")
        raise
    except Exception as exc:
        logger.exception("[sync_tx] falha fatal")
        yield _sse({"status": "error", "message": mensagem_erro(exc)})


def vencimentos_por_liquidacao(payment_uid: str, n: int) -> list | None:
    """RN-05: datas de liquidação das N parcelas do pagamento, se TODAS já tiverem transação de venda."""
    with SessionLocal() as s:
        rows = s.execute(text("""
            SELECT installment, MIN(date) AS data FROM public.eskolare_transactions
            WHERE payment_uid = CAST(:p AS uuid) AND event = 'sale' AND date IS NOT NULL
            GROUP BY installment
        """), {"p": payment_uid}).all()
    datas = {r.installment: r.data for r in rows}
    return [datas[i] for i in range(1, n + 1)] if all(i in datas for i in range(1, n + 1)) else None
