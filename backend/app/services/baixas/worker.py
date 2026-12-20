"""Worker da fila de baixas (outbox_jobs). RN-02, RN-10.

- Claim com FOR UPDATE SKIP LOCKED: dois processos nunca pegam o mesmo job.
- Antes de TODO POST, consulta a parcela: se já tem baixa (crash depois do 200, ou baixa feita
  à mão no CA), só grava o id. Nunca cria uma segunda baixa.
- 4xx → FAILED (repetir não resolve). 5xx/timeout/rede → nova tentativa em 60 s, 5 min, 30 min,
  2 h, 6 h..., até 8 tentativas; depois FAILED + alerta.
- Em DRY_RUN não processa nada (os jobs esperam).
"""
import logging
import threading
from datetime import timedelta

import httpx
from sqlalchemy import text

from app.database import SessionLocal
from app.services import conciliacao_eskolare
from app.services.conta_azul import baixas as ca_baixas
from app.services.conta_azul.auth import ContaAzulAuthError
from app.services.conta_azul.configuracoes import obter_configuracao_atual
from app.services.conta_azul.receitas import ContaAzulApiError, ResultadoIncertoError, data_local
from app.services.conta_azul.settings import get_settings
from . import fila, regras

logger = logging.getLogger(__name__)

ESPERAS = [60, 300, 1800, 7200, 21600]   # segundos; depois da última, repete 6 h
MAX_TENTATIVAS = 8
PRESO_APOS = timedelta(minutes=10)
INTERVALO_S = 60


def espera(tentativas: int) -> int:
    """Segundos até a próxima tentativa, depois de `tentativas` falhas."""
    return ESPERAS[min(tentativas, len(ESPERAS)) - 1]


def _soltar_presos(s) -> None:
    """Job em RUNNING há muito tempo: o processo morreu. Volta para a fila (o GET evita duplicar)."""
    n = s.execute(text("UPDATE public.outbox_jobs SET status = 'PENDING', atualizado_em = NOW() "
                       "WHERE status = 'RUNNING' AND iniciado_em < NOW() - :t"), {"t": PRESO_APOS}).rowcount
    if n:
        logger.warning("[baixas] %d job(s) presos voltaram para a fila", n)


def _clamar(limite: int, ambiente: str) -> list[dict]:
    with SessionLocal() as s:
        _soltar_presos(s)
        rows = s.execute(text("""
            UPDATE public.outbox_jobs SET status = 'RUNNING', tentativas = tentativas + 1,
                   iniciado_em = NOW(), atualizado_em = NOW()
            WHERE id IN (SELECT id FROM public.outbox_jobs
                         WHERE status = 'PENDING' AND proxima_em <= NOW() AND ambiente = :a
                         ORDER BY proxima_em FOR UPDATE SKIP LOCKED LIMIT :n)
            RETURNING id, batch_id, tentativas
        """), {"n": limite, "a": ambiente}).mappings().all()
        s.commit()
    return [dict(r) for r in rows]


def _carregar(batch_id: int) -> dict | None:
    with SessionLocal() as s:
        r = s.execute(text("""
            SELECT b.*, b.eskolare_uid::text AS batch_uid, b.payment_uid::text AS payment_uid_txt,
                   o.conta_azul_parcelas
            FROM public.eskolare_batches b
            LEFT JOIN public.eskolare_payments p ON p.eskolare_uid = b.payment_uid
            LEFT JOIN public.eskolare_orders o ON o.eskolare_uid = p.order_uid
            WHERE b.id = :id
        """), {"id": batch_id}).mappings().first()
    return dict(r) if r else None


def _concluir(job_id: int, batch_id: int, baixa_id: str | None, status_envio: str, msg: str | None, ambiente: str) -> None:
    """Job e parcela na mesma transação: nunca fica baixa feita sem o id gravado."""
    with SessionLocal() as s:
        s.execute(text("""
            UPDATE public.eskolare_batches SET conta_azul_baixa_id = COALESCE(:b, conta_azul_baixa_id),
                   conta_azul_ambiente = CASE WHEN :b IS NULL THEN conta_azul_ambiente ELSE :a END,
                   status_envio = :s, mensagem_erro = :m, atualizado_em = NOW()
            WHERE id = :id
        """), {"b": baixa_id, "a": ambiente, "s": status_envio, "m": msg, "id": batch_id})
        s.execute(text("UPDATE public.outbox_jobs SET status = 'DONE', ultimo_erro = :m, atualizado_em = NOW() WHERE id = :j"),
                  {"m": msg, "j": job_id})
        s.commit()


def _reagendar(job: dict, msg: str, definitivo: bool, contar: bool = True) -> None:
    falhou = definitivo or (contar and job["tentativas"] >= MAX_TENTATIVAS)
    tentativas = job["tentativas"] if contar else job["tentativas"] - 1
    with SessionLocal() as s:
        s.execute(text("""
            UPDATE public.outbox_jobs SET status = :st, tentativas = :t, ultimo_erro = :m,
                   proxima_em = NOW() + :e, atualizado_em = NOW() WHERE id = :j
        """), {"st": "FAILED" if falhou else "PENDING", "t": tentativas, "m": msg[:4000],
               "e": timedelta(seconds=espera(max(tentativas, 1))), "j": job["id"]})
        if falhou:
            s.execute(text("UPDATE public.eskolare_batches SET status_envio = 'ERRO', mensagem_erro = :m, atualizado_em = NOW() "
                           "WHERE id = :b"), {"m": msg[:4000], "b": job["batch_id"]})
        s.commit()
    if falhou:
        logger.critical("[baixas] job=%s FALHOU de vez: %s", job["id"], msg)   # alerta: Dashboard mostra as falhas


def processar_job(job: dict, ambiente: str, conta_financeira: str) -> str:
    """Executa 1 job. Retorna 'feita', 'ja_existia', 'ignorado', 'reagendado' ou 'falhou'."""
    b = _carregar(job["batch_id"])
    if b is None:
        _concluir(job["id"], job["batch_id"], None, "IGNORADO", "Parcela não existe mais.", ambiente)
        return "ignorado"
    if not regras.should_create_baixa(b["batch_status"], b["tem_chargeback"], b["conta_azul_baixa_id"]):
        # O estado mudou desde que entrou na fila (ex.: chargeback): a fila não decide, só a regra
        _concluir(job["id"], b["id"], None, b["status_envio"], "Não precisa mais de baixa.", ambiente)
        return "ignorado"
    try:
        parcelas = b["conta_azul_parcelas"] or []
        parcela_id = regras.resolve_parcela_id(parcelas, b["payment_uid_txt"], b["installment"])
        existente = ca_baixas.baixa_existente(parcela_id)
        if existente:
            _concluir(job["id"], b["id"], existente, "ENVIADO", "A parcela já tinha baixa no Conta Azul.", ambiente)
            return "ja_existia"
        taxa = (b["commission_amount"] or 0) + (b["anticipation_amount"] or 0)
        payload = regras.build_baixa_payload(
            valor_parcela=regras.valor_da_parcela(parcelas, parcela_id), taxa=taxa,
            data=regras.data_pagamento(b["data_saque"], b["data_liquidacao"], data_local),
            conta_financeira=conta_financeira, batch_number=b["batch_number"], installment=b["installment"],
            gross=b["gross_amount"] or 0, net=b["net_amount"] or 0)
        baixa_id = ca_baixas.criar_baixa(parcela_id, payload)
    except regras.InconsistencyError as exc:
        _concluir(job["id"], b["id"], None, "VERIFICAR_MANUAL", str(exc), ambiente)
        logger.error("[baixas] batch=%s/%s inconsistente: %s", b["batch_number"], b["installment"], exc)
        return "falhou"
    except ContaAzulAuthError as exc:   # falta conexão: não é culpa do job, não gasta tentativa
        _reagendar(job, f"Conta Azul desconectado: {exc}", definitivo=False, contar=False)
        return "reagendado"
    except ContaAzulApiError as exc:
        definitivo = 400 <= exc.status_code < 500 and exc.status_code != 429
        _reagendar(job, str(exc), definitivo)
        return "falhou" if definitivo else "reagendado"
    except (ResultadoIncertoError, httpx.HTTPError) as exc:   # a próxima tentativa consulta antes (RN-10)
        _reagendar(job, str(exc), False)
        return "reagendado"
    _concluir(job["id"], b["id"], baixa_id, "ENVIADO", None, ambiente)
    return "feita"


def processar_fila(limite: int = 50) -> dict:
    """Processa os jobs vencidos. Seguro em paralelo (SKIP LOCKED)."""
    s = get_settings()
    if s.dry_run:
        return {"dry_run": True}
    conta = (obter_configuracao_atual() or {}).get("conta_financeira")
    if not conta:
        return {"erro": "Conta financeira padrão não configurada."}
    stats: dict[str, int] = {}
    for job in _clamar(limite, s.env):
        r = processar_job(job, s.env, conta)
        stats[r] = stats.get(r, 0) + 1
    if stats:
        logger.info("[baixas] fila processada %s", stats)
        conciliacao_eskolare.limpar_cache(suave=True)   # baixas novas aparecem na conciliação sem travar a tela
    return stats


def processar_job_id(job_id: int) -> str | None:
    """Processa UM job agora (botão "Dar baixa"/"Reenviar" da conciliação, RN-16).

    Mesmo caminho do laço (processar_job: GET antes do POST, mesmos valores). Claim por id com
    SKIP LOCKED: se o laço já pegou este job, aqui não faz nada (clique duplo não duplica).
    """
    s = get_settings()
    conta = (obter_configuracao_atual() or {}).get("conta_financeira")
    if s.dry_run or not conta:
        return None
    with SessionLocal() as ss:
        job = ss.execute(text("""
            UPDATE public.outbox_jobs SET status = 'RUNNING', tentativas = tentativas + 1,
                   iniciado_em = NOW(), atualizado_em = NOW()
            WHERE id = (SELECT id FROM public.outbox_jobs WHERE id = :id AND status = 'PENDING' AND ambiente = :a
                        FOR UPDATE SKIP LOCKED)
            RETURNING id, batch_id, tentativas
        """), {"id": job_id, "a": s.env}).mappings().first()
        ss.commit()
    if job is None:
        return None
    try:
        return processar_job(dict(job), s.env, conta)
    finally:
        conciliacao_eskolare.limpar_cache()   # a tela busca de novo quando o job termina


def tentar_falhas_de_novo() -> int:
    """Botão da tela: falhas definitivas voltam para a fila (depois de corrigir a causa)."""
    with SessionLocal() as s:
        n = s.execute(text("UPDATE public.outbox_jobs SET status = 'PENDING', tentativas = 0, proxima_em = NOW(), "
                           "atualizado_em = NOW() WHERE status = 'FAILED' AND ambiente = :a"), {"a": get_settings().env}).rowcount
        s.execute(text("UPDATE public.eskolare_batches SET status_envio = 'PENDENTE_ENVIO', mensagem_erro = 'Na fila de novo.' "
                       "WHERE status_envio = 'ERRO'"))
        s.commit()
    return n


def resumo() -> dict:
    """Contagens para o Dashboard (só banco)."""
    ambiente = get_settings().env
    with SessionLocal() as s:
        b = dict(s.execute(text("""
            SELECT COUNT(*) FILTER (WHERE batch_status NOT IN ('WITHDRAWN', 'COMPLETED') AND status_envio = 'PENDENTE_ENVIO') AS aguardando_saque,
                   COUNT(*) FILTER (WHERE batch_status IN ('WITHDRAWN', 'COMPLETED') AND status_envio = 'PENDENTE_ENVIO'
                                    AND conta_azul_parcela_id IS NULL) AS aguardando_entrada,
                   COUNT(*) FILTER (WHERE status_envio = 'ENVIADO') AS feitas,
                   COUNT(*) FILTER (WHERE status_envio = 'ERRO') AS falhas,
                   COUNT(*) FILTER (WHERE status_envio = 'VERIFICAR_MANUAL') AS verificar
            FROM public.eskolare_batches
        """)).mappings().one())
        b["na_fila"] = s.execute(text("SELECT COUNT(*) FROM public.outbox_jobs WHERE status IN ('PENDING', 'RUNNING') "
                                      "AND ambiente = :a"), {"a": ambiente}).scalar()
        b["ultimo_sync"] = s.execute(text("SELECT MAX(sincronizado_em) FROM public.eskolare_transactions")).scalar()
        b["fila_atrasada"] = s.execute(text("SELECT COUNT(*) FROM public.outbox_jobs WHERE status = 'PENDING' "
                                            "AND ambiente = :a AND proxima_em < NOW() - INTERVAL '15 minutes'"), {"a": ambiente}).scalar()
    return b


class _Laco(threading.Thread):
    """Processa a fila a cada minuto dentro do processo do FastAPI (não há cron ainda)."""

    def __init__(self) -> None:
        super().__init__(daemon=True, name="baixas-worker")
        self.parar = threading.Event()

    def run(self) -> None:
        avisou = False
        while not self.parar.wait(INTERVALO_S):
            try:
                if not fila.schema_pronto():   # 1 aviso, não um traceback por minuto
                    if not avisou:
                        logger.warning("[baixas] worker parado: %s Reconfere a cada minuto.", fila.MSG_SCHEMA)
                        avisou = True
                    continue
                processar_fila()
            except Exception:
                logger.exception("[baixas] laço do worker falhou; tenta de novo no próximo minuto")


def iniciar_laco() -> _Laco:
    laco = _Laco()
    laco.start()
    return laco
