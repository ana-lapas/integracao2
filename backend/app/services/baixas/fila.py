"""Decide, para cada parcela (eskolare_batches), se vai para a fila de baixa (RN-02, RN-14, RN-15).

Roda no fim do sync de transações e depois de cada envio de entradas ao CA (a parcela pode
ter acabado de ganhar a entrada no CA). Idempotente: o job tem `dedup_key` único.
"""
import logging
from collections import Counter

from sqlalchemy import text

from app.database import SessionLocal
from app.services import conciliacao_eskolare
from app.services.conta_azul.settings import get_settings
from . import regras

logger = logging.getLogger(__name__)

TIPO_BAIXA = "ESKOLARE_CREATE_BAIXA"

MIGRACAO = "migrations/2026-12-19_transacoes.sql"
MSG_SCHEMA = f"Banco desatualizado: rode {MIGRACAO} no Supabase."

# Uma coluna que só existe no formato novo de cada tabela (o Supabase já teve uma versão antiga)
_MARCADORES = {"eskolare_transactions": "payment_uid", "eskolare_batches": "anticipation_amount", "outbox_jobs": "tipo"}
_schema_ok = False   # cache só do "pronto": depois de migrado não volta atrás; enquanto não, reconfere


class SchemaDesatualizadoError(RuntimeError):
    """A migração das baixas não rodou. `mensagem_publica` é segura para mostrar na tela."""
    mensagem_publica = MSG_SCHEMA


def schema_pronto() -> bool:
    """As 3 tabelas das baixas existem no formato novo? Evita UndefinedColumn em todo canto."""
    global _schema_ok
    if _schema_ok:
        return True
    with SessionLocal() as s:
        achados = s.execute(text("""
            SELECT table_name, column_name FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = ANY(:t) AND column_name = ANY(:c)
        """), {"t": list(_MARCADORES), "c": list(_MARCADORES.values())}).all()
    _schema_ok = {(t, c) for t, c in achados} >= set(_MARCADORES.items())
    return _schema_ok


def dedup_key(ambiente: str, batch_number: str, installment: int) -> str:
    """Uma baixa por parcela e por conta do CA (teste e produção são contas diferentes, RN-11)."""
    return f"baixa:{ambiente}:{batch_number}:{installment}"


_SQL_CANDIDATAS = """
    SELECT b.id, b.eskolare_uid::text AS batch_uid, b.installment, b.batch_number, b.payment_uid::text AS payment_uid,
           b.batch_status, b.tem_chargeback, b.conta_azul_baixa_id, b.conta_azul_ambiente, b.status_envio,
           p.status AS payment_status, p.status_envio AS payment_envio, o.conta_azul_parcelas
    FROM public.eskolare_batches b
    LEFT JOIN public.eskolare_payments p ON p.eskolare_uid = b.payment_uid
    LEFT JOIN public.eskolare_orders o ON o.eskolare_uid = p.order_uid
    WHERE b.status_envio <> 'ENVIADO' OR b.batch_status = 'REVERTED' OR b.tem_chargeback
"""


def reavaliar(ids: list[int] | None = None) -> dict:
    """Aplica evaluate_transition às parcelas em aberto. Retorna contagens para o log/SSE."""
    ambiente = get_settings().env
    filtro = "" if ids is None else " AND b.id = ANY(:ids)"
    sql = _SQL_CANDIDATAS.replace("WHERE ", "WHERE (", 1) + ")" + filtro
    with SessionLocal() as s:
        rows = s.execute(text(sql), {"ids": ids or []}).mappings().all()
        mudancas, jobs, contagem, verificar = [], [], Counter(), []
        for r in rows:
            # Baixa feita em OUTRA conta do CA não vale aqui: a virada (RN-11) limpa antes
            baixa = r["conta_azul_baixa_id"] if r["conta_azul_ambiente"] in (None, ambiente) else None
            d = regras.evaluate_transition(
                r, baixa_id=baixa, status_atual=r["status_envio"], payment_status=r["payment_status"],
                payment_envio=r["payment_envio"], parcelas_ca=r["conta_azul_parcelas"] or [],
                payment_uid=r["payment_uid"], installment=r["installment"])
            if d is None:
                continue
            contagem[d.status_envio] += 1
            if d.status_envio == "VERIFICAR_MANUAL" and len(verificar) < 5:   # amostra para o log do cron
                verificar.append(f"{r['batch_number']}/{r['installment']}")
            mudancas.append({"id": r["id"], "s": d.status_envio, "m": d.motivo, "p": d.parcela_id})
            if d.enfileirar:
                jobs.append({"t": TIPO_BAIXA, "k": dedup_key(ambiente, r["batch_number"], r["installment"]),
                             "b": r["id"], "a": ambiente})
        if mudancas:
            s.execute(text("""
                UPDATE public.eskolare_batches SET status_envio = :s, mensagem_erro = :m,
                    conta_azul_parcela_id = COALESCE(:p, conta_azul_parcela_id), atualizado_em = NOW()
                WHERE id = :id AND (status_envio IS DISTINCT FROM :s OR mensagem_erro IS DISTINCT FROM :m
                                    OR conta_azul_parcela_id IS DISTINCT FROM COALESCE(:p, conta_azul_parcela_id))
            """), mudancas)
        novos = 0
        for j in jobs:   # DO NOTHING: job da mesma parcela já existe (pendente, feito ou com falha)
            novos += s.execute(text("""
                INSERT INTO public.outbox_jobs (tipo, dedup_key, batch_id, ambiente) VALUES (:t, :k, :b, :a)
                ON CONFLICT (dedup_key) DO NOTHING
            """), j).rowcount
        s.commit()
    conciliacao_eskolare.limpar_cache()   # a tela de conciliação mostra status e baixas atualizados
    if contagem.get("VERIFICAR_MANUAL"):
        logger.warning("[baixas] %d parcela(s) para verificar no Conta Azul", contagem["VERIFICAR_MANUAL"])
    # RN-15: VERIFICAR_MANUAL nunca vira job; os exemplos (batch/parcela) só confirmam quais são no log
    return {"baixas_na_fila": novos, "baixas_verificar": contagem.get("VERIFICAR_MANUAL", 0),
            "baixas_verificar_exemplos": verificar}


def reavaliar_pagamentos(payment_uids: list[str]) -> dict:
    """Depois de criar entradas no CA: as parcelas desses pagamentos podem ir para a fila."""
    if not payment_uids:
        return {}
    if not schema_pronto():   # o envio ao CA não pode falhar por causa das baixas
        logger.warning("[baixas] %s As baixas desses pagamentos ficam para depois.", MSG_SCHEMA)
        return {}
    with SessionLocal() as s:
        ids = [r[0] for r in s.execute(text("SELECT id FROM public.eskolare_batches WHERE payment_uid = ANY(CAST(:p AS uuid[]))"),
                                       {"p": payment_uids}).all()]
    return reavaliar(ids) if ids else {}


def reenfileirar_transitorios() -> int:
    """Baixas que falharam de vez por erro TRANSITÓRIO (5xx, 429, timeout, rede) voltam para a fila (cron, etapa 6).

    404/4xx nunca voltam (regras.erro_transitorio): repetir não resolve; a parcela fica em ERRO para
    a pessoa decidir na tela (ex.: Recriar entrada, RN-17). O worker ainda consulta o CA antes do POST.
    """
    ambiente = get_settings().env
    with SessionLocal() as s:
        falhas = s.execute(text("SELECT id, batch_id, ultimo_erro FROM public.outbox_jobs "
                                "WHERE status = 'FAILED' AND ambiente = :a"), {"a": ambiente}).mappings().all()
        voltam = [f for f in falhas if regras.erro_transitorio(f["ultimo_erro"])]
        if voltam:
            s.execute(text("UPDATE public.outbox_jobs SET status = 'PENDING', tentativas = 0, proxima_em = NOW(), "
                           "atualizado_em = NOW() WHERE id = ANY(:ids)"), {"ids": [f["id"] for f in voltam]})
            s.execute(text("UPDATE public.eskolare_batches SET status_envio = 'PENDENTE_ENVIO', "
                           "mensagem_erro = 'Na fila de novo (erro temporário).', atualizado_em = NOW() "
                           "WHERE id = ANY(:ids) AND status_envio = 'ERRO'"), {"ids": [f["batch_id"] for f in voltam]})
        s.commit()
    if voltam:
        logger.info("[baixas] %d baixa(s) com erro temporário voltaram para a fila", len(voltam))
        conciliacao_eskolare.limpar_cache()
    return len(voltam)
