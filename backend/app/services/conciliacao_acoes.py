"""Ações da tela de conciliação sobre o Conta Azul: dar baixa, reenviar e recriar entrada (RN-16, RN-17).

[Enviar] não está aqui: o front usa o envio que já existe (/conta-azul/sync/bulk), que cria
1 entrada com N parcelas por pagamento, com trava, recuperação e RN-13.

Toda ação confere o estado ANTES: se o destino já foi atingido, não faz nada ("ja_feito");
se não é permitida no estado, AcaoInvalidaError com o motivo (vira 409 na rota).
A baixa em si é sempre do worker (processar_job), nunca daqui (RN-02).
"""
from __future__ import annotations

import json
import logging
import threading
from typing import Any

from sqlalchemy import text

from app.database import SessionLocal
from app.services import conciliacao_eskolare as conciliacao
from app.services.baixas import fila, regras, worker
from app.services.conta_azul import baixas as ca_baixas
from app.services.conta_azul.configuracoes import obter_configuracao_atual
from app.services.conta_azul.receitas import listar_parcelas_evento
from app.services.conta_azul.settings import get_settings

logger = logging.getLogger(__name__)

MSG_APAGADA = ("A parcela foi apagada no Conta Azul (a entrada ficou sem parcelas). "
               "Use \"Recriar entrada\" para criar uma nova.")


class AcaoInvalidaError(Exception):
    """A ação não vale no estado atual. A mensagem explica o porquê (vai para a tela)."""


class NaoEncontradoError(Exception):
    pass


_SQL_PARCELA = text("""
    SELECT b.id, b.eskolare_uid::text AS batch_uid, b.installment, b.batch_number, b.batch_status, b.tem_chargeback,
           b.status_envio, b.mensagem_erro, b.conta_azul_baixa_id, b.conta_azul_ambiente,
           b.payment_uid::text AS payment_uid, p.code, p.status AS payment_status,
           p.status_envio AS payment_envio, p.mensagem_erro AS payment_erro, o.conta_azul_parcelas,
           j.id AS job_id, j.status AS job_status, j.ultimo_erro AS job_erro
    FROM public.eskolare_batches b
    LEFT JOIN public.eskolare_payments p ON p.eskolare_uid = b.payment_uid
    LEFT JOIN public.eskolare_orders o ON o.eskolare_uid = p.order_uid
    LEFT JOIN LATERAL (
        SELECT id, status, ultimo_erro FROM public.outbox_jobs
        WHERE batch_id = b.id AND ambiente = :ambiente ORDER BY id DESC LIMIT 1
    ) j ON TRUE
    WHERE b.eskolare_uid = CAST(:batch AS uuid) AND b.installment = :inst
""")


def _carregar(batch_uid: str, installment: int, ambiente: str) -> dict:
    with SessionLocal() as s:
        r = s.execute(_SQL_PARCELA, {"batch": batch_uid, "inst": installment, "ambiente": ambiente}).mappings().first()
    if r is None:
        raise NaoEncontradoError("Parcela não encontrada.")
    return dict(r)


def _estado(r: dict, ambiente: str) -> tuple[str, str | None, str | None]:
    """Mesma regra da lista (conciliacao.ca_status_parcela): a tela e a ação nunca discordam."""
    parcela = {**r, "n_chargeback": 1 if r["tem_chargeback"] else 0}
    pagamento = {"status": r["payment_status"], "status_envio": r["payment_envio"], "mensagem_erro": r["payment_erro"]}
    return conciliacao.ca_status_parcela(parcela, pagamento, ambiente)


def _por_que_nao(estado: str, r: dict, motivo: str | None) -> str:
    """Explicação para a tela quando a ação pedida não vale agora."""
    if estado == conciliacao.CA_NAO_ENVIADO:
        return "A entrada desta parcela ainda não existe no Conta Azul: envie o pedido primeiro."
    if estado == conciliacao.CA_EM_ABERTO:
        # RN-02: baixa só quando o dinheiro cai na conta da escola
        return f"A Eskolare ainda não sacou esta parcela (situação: {r['batch_status']}). A baixa só entra depois do saque."
    if estado == conciliacao.CA_ERRO:
        return "Esta parcela está com erro: use Reenviar."
    return motivo or f"Nada a fazer: a parcela está em {estado}."


def _exigir_envio_real() -> None:
    """Ações que gravam no CA. Em simulação, nada pode ser gravado (DRY_RUN)."""
    if get_settings().dry_run:
        raise AcaoInvalidaError("Modo simulação (CONTA_AZUL_DRY_RUN): nada é gravado no Conta Azul.")
    if not fila.schema_pronto():
        raise AcaoInvalidaError(fila.MSG_SCHEMA)
    if not (obter_configuracao_atual() or {}).get("conta_financeira"):
        raise AcaoInvalidaError("Escolha a conta financeira padrão em Configurações antes de dar baixa.")


def _processar(job_id: int) -> None:
    try:
        worker.processar_job_id(job_id)
    except Exception:   # thread: o erro vai para o log; o job fica para o laço do worker
        logger.exception("[conciliacao] job=%s falhou ao processar na hora", job_id)


def _enfileirar_agora(r: dict, ambiente: str) -> int:
    """Garante o job de baixa desta parcela e processa já, numa thread (o POST responde na hora).

    dedup_key única por parcela e conta do CA: clique duplo encontra o MESMO job. Job FAILED/DONE
    volta para a fila (o estado já foi conferido; o worker ainda consulta o CA antes do POST).
    """
    chave = fila.dedup_key(ambiente, r["batch_number"], r["installment"])
    with SessionLocal() as s:
        s.execute(text("""
            UPDATE public.eskolare_batches SET status_envio = 'PENDENTE_ENVIO', mensagem_erro = NULL, atualizado_em = NOW()
            WHERE id = :id AND status_envio = 'ERRO'
        """), {"id": r["id"]})
        job_id = s.execute(text("""
            INSERT INTO public.outbox_jobs (tipo, dedup_key, batch_id, ambiente) VALUES (:t, :k, :b, :a)
            ON CONFLICT (dedup_key) DO UPDATE SET status = 'PENDING', tentativas = 0, proxima_em = NOW(),
                   ultimo_erro = NULL, batch_id = EXCLUDED.batch_id, atualizado_em = NOW()
            WHERE public.outbox_jobs.status <> 'RUNNING'
            RETURNING id
        """), {"t": fila.TIPO_BAIXA, "k": chave, "b": r["id"], "a": ambiente}).scalar()
        if job_id is None:   # já está rodando: devolve o mesmo
            job_id = s.execute(text("SELECT id FROM public.outbox_jobs WHERE dedup_key = :k"), {"k": chave}).scalar()
        s.commit()
    conciliacao.limpar_cache()
    threading.Thread(target=_processar, args=(job_id,), daemon=True, name=f"baixa-{job_id}").start()
    return job_id


def baixar(batch_uid: str, installment: int) -> dict:
    """[Dar baixa] (RN-16): antecipa a baixa automática, com a MESMA regra e os MESMOS valores (bruto + taxa)."""
    ambiente = get_settings().env
    r = _carregar(batch_uid, installment, ambiente)
    estado, motivo, acao = _estado(r, ambiente)
    if estado == conciliacao.CA_BAIXADO:
        return {"resultado": "ja_feito", "baixa_id": r["conta_azul_baixa_id"]}
    if estado == conciliacao.CA_ENVIANDO and r["job_id"]:
        return {"resultado": "na_fila", "job_id": r["job_id"]}   # clique duplo: o mesmo job
    if acao != conciliacao.ACAO_BAIXAR:
        raise AcaoInvalidaError(_por_que_nao(estado, r, motivo))
    _exigir_envio_real()
    return {"resultado": "na_fila", "job_id": _enfileirar_agora(r, ambiente)}


def _entrada_da_parcela(r: dict) -> dict:
    """Entrada no CA desta parcela (mesmo pagamento e mesmo número, RN-03)."""
    entradas = r["conta_azul_parcelas"] or []
    try:
        parcela_id = regras.resolve_parcela_id(entradas, r["payment_uid"], r["installment"])
    except regras.InconsistencyError as exc:
        raise AcaoInvalidaError(str(exc)) from exc
    return next(e for e in entradas if e.get("parcela_id") == parcela_id)


def reenviar(batch_uid: str, installment: int) -> dict:
    """[Reenviar] decide pelo estado:

    - a entrada nem foi criada (envio deu erro) → "enviar" (o front usa o envio normal);
    - a parcela existe no CA e já tem baixa → grava o id (reconcilia, sem POST);
    - a parcela existe sem baixa → volta para a fila e processa já;
    - a parcela foi apagada no CA → "entrada_apagada" (o front oferece Recriar, RN-17).
    """
    ambiente = get_settings().env
    r = _carregar(batch_uid, installment, ambiente)
    estado, motivo, acao = _estado(r, ambiente)
    if estado == conciliacao.CA_BAIXADO:
        return {"resultado": "ja_feito", "baixa_id": r["conta_azul_baixa_id"]}
    if estado == conciliacao.CA_ENVIANDO and r["job_id"]:
        return {"resultado": "na_fila", "job_id": r["job_id"]}
    if acao != conciliacao.ACAO_REENVIAR:
        raise AcaoInvalidaError(_por_que_nao(estado, r, motivo))
    if r["payment_envio"] != "ENVIADO":
        return {"resultado": "enviar", "payment_uid": r["payment_uid"], "code": r["code"]}

    _exigir_envio_real()
    entrada = _entrada_da_parcela(r)
    if not ca_baixas.parcela_existe(entrada["parcela_id"]):
        # Confirma pela lista do evento antes de concluir que sumiu (RN-17: recriar só com certeza)
        if entrada["parcela_id"] not in {p.get("id") for p in listar_parcelas_evento(entrada["evento_id"])}:
            with SessionLocal() as s:
                s.execute(text("UPDATE public.eskolare_batches SET status_envio = 'ERRO', mensagem_erro = :m, "
                               "atualizado_em = NOW() WHERE id = :id"), {"m": MSG_APAGADA, "id": r["id"]})
                s.commit()
            conciliacao.limpar_cache()
            logger.warning("[conciliacao] parcela %s apagada no CA (batch %s/%s)",
                           entrada["parcela_id"], r["batch_number"], r["installment"])
            return {"resultado": "entrada_apagada", "payment_uid": r["payment_uid"], "code": r["code"]}

    existente = ca_baixas.baixa_existente(entrada["parcela_id"])
    if existente:   # baixa feita à mão no CA ou por uma tentativa que não gravou o id
        with SessionLocal() as s:
            s.execute(text("""
                UPDATE public.eskolare_batches SET conta_azul_baixa_id = :b, conta_azul_ambiente = :a, status_envio = 'ENVIADO',
                       mensagem_erro = 'A parcela já tinha baixa no Conta Azul.', atualizado_em = NOW() WHERE id = :id
            """), {"b": existente, "a": ambiente, "id": r["id"]})
            s.execute(text("UPDATE public.outbox_jobs SET status = 'DONE', atualizado_em = NOW() "
                           "WHERE batch_id = :id AND ambiente = :a AND status <> 'DONE'"), {"id": r["id"], "a": ambiente})
            s.commit()
        conciliacao.limpar_cache()
        return {"resultado": "ja_feito", "baixa_id": existente}
    if r["batch_status"] not in conciliacao.STATUS_SACADO:   # RN-02: erro antigo, mas ainda não sacou
        raise AcaoInvalidaError(_por_que_nao(conciliacao.CA_EM_ABERTO, r, None))
    return {"resultado": "na_fila", "job_id": _enfileirar_agora(r, ambiente)}


def recriar(code: str) -> dict:
    """[Recriar entrada] (RN-17): só quando TODAS as parcelas desta entrada sumiram do CA.

    Esquece a entrada antiga deste pagamento (nada é apagado no CA) e deixa o pagamento pronto
    para o envio normal, que cria uma entrada nova. As baixas entram sozinhas depois.
    """
    ambiente = get_settings().env
    _exigir_envio_real()
    with SessionLocal() as s:
        p = s.execute(text("""
            SELECT p.eskolare_uid::text AS payment_uid, p.code, p.status_envio, p.conta_azul_ambiente,
                   o.eskolare_uid::text AS order_uid, o.conta_azul_parcelas
            FROM public.eskolare_payments p JOIN public.eskolare_orders o ON o.eskolare_uid = p.order_uid
            WHERE p.code = :c
        """), {"c": code}).mappings().first()
    if p is None:
        raise NaoEncontradoError("Pagamento não encontrado.")
    todas = list(p["conta_azul_parcelas"] or [])
    minhas = [e for e in todas if e.get("payment_uid") == p["payment_uid"]]
    if not minhas:
        raise AcaoInvalidaError("Este pagamento não tem entrada no Conta Azul: use Enviar.")
    if p["conta_azul_ambiente"] not in (None, ambiente):   # RN-11: a entrada é da outra conta do CA
        raise AcaoInvalidaError("A entrada deste pagamento foi criada na outra conta do Conta Azul.")
    vivas = []
    for evento_id in {e.get("evento_id") for e in minhas}:
        ids = {x.get("id") for x in listar_parcelas_evento(evento_id)}
        vivas += [e for e in minhas if e.get("evento_id") == evento_id and e.get("parcela_id") in ids]
    if vivas:   # recriar agora duplicaria a receita no CA
        raise AcaoInvalidaError(f"{len(vivas)} parcela(s) desta entrada ainda existem no Conta Azul. "
                                "Recriar duplicaria a receita: confira no Conta Azul.")

    restantes = [e for e in todas if e.get("payment_uid") != p["payment_uid"]]
    primeira = restantes[0] if restantes else {}
    msg = "Entrada anterior apagada no Conta Azul: criar de novo."
    with SessionLocal() as s:   # tudo ou nada
        rodando = s.execute(text("""
            SELECT COUNT(*) FROM public.outbox_jobs j JOIN public.eskolare_batches b ON b.id = j.batch_id
            WHERE b.payment_uid = CAST(:p AS uuid) AND j.status = 'RUNNING'
        """), {"p": p["payment_uid"]}).scalar()
        if rodando:
            raise AcaoInvalidaError("Há uma baixa deste pagamento sendo processada agora. Tente em 1 minuto.")
        s.execute(text("""
            UPDATE public.eskolare_orders SET conta_azul_parcelas = CAST(:j AS jsonb), conta_azul_receita_id = :ev,
                   conta_azul_parcela_id = :pid, status_envio = 'PENDENTE_ENVIO', mensagem_erro = :m
            WHERE eskolare_uid = CAST(:o AS uuid)
        """), {"j": json.dumps(restantes, default=str), "ev": primeira.get("evento_id"),
               "pid": primeira.get("parcela_id"), "m": msg, "o": p["order_uid"]})
        s.execute(text("UPDATE public.eskolare_payments SET status_envio = 'PENDENTE_ENVIO', mensagem_erro = :m, "
                       "conta_azul_ambiente = NULL WHERE eskolare_uid = CAST(:p AS uuid)"), {"m": msg, "p": p["payment_uid"]})
        # Jobs das parcelas apagadas: sem isso, a dedup_key impediria a baixa da entrada nova
        s.execute(text("""
            DELETE FROM public.outbox_jobs WHERE batch_id IN
                (SELECT id FROM public.eskolare_batches WHERE payment_uid = CAST(:p AS uuid))
        """), {"p": p["payment_uid"]})
        s.execute(text("""
            UPDATE public.eskolare_batches SET status_envio = 'PENDENTE_ENVIO', mensagem_erro = :m,
                   conta_azul_parcela_id = NULL, conta_azul_baixa_id = NULL, conta_azul_ambiente = NULL, atualizado_em = NOW()
            WHERE payment_uid = CAST(:p AS uuid)
        """), {"m": msg, "p": p["payment_uid"]})
        s.commit()
    conciliacao.limpar_cache()
    logger.warning("[conciliacao] entrada do pagamento %s esquecida para recriar (parcelas apagadas no CA: %s)",
                   code, [e.get("parcela_id") for e in minhas])
    return {"resultado": "pronto_para_enviar", "payment_uid": p["payment_uid"], "code": code, "parcelas": len(minhas)}


def status_job(job_id: int) -> dict | None:
    """Polling da tela: estado do job e da parcela."""
    with SessionLocal() as s:
        r = s.execute(text("""
            SELECT j.id, j.status, j.tentativas, j.ultimo_erro, b.status_envio, b.mensagem_erro, b.conta_azul_baixa_id
            FROM public.outbox_jobs j LEFT JOIN public.eskolare_batches b ON b.id = j.batch_id
            WHERE j.id = :id AND j.ambiente = :a
        """), {"id": job_id, "a": get_settings().env}).mappings().first()
    if r is None:
        return None
    d: dict[str, Any] = dict(r)
    d["concluido"] = d["status"] in ("DONE", "FAILED")
    return d
