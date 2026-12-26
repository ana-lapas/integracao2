"""Rotas internas (sem JWT de usuário): disparo manual do cron, protegido por segredo compartilhado.

`POST /api/v1/internal/cron/conciliacao` com o header `X-Cron-Secret: <CRON_SECRET>`.
Roda a MESMA função do Railway Cron (app.cron.conciliacao.executar), numa thread: o pipeline
leva minutos e estouraria o timeout HTTP. Nada aqui chama HTTP do próprio backend.
"""
import hmac
import logging
import os
import threading

from fastapi import APIRouter, Header, HTTPException

from app.cron import conciliacao as cron

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/internal", tags=["internal"])


def _exigir_segredo(recebido: str | None) -> None:
    """Comparação em tempo constante. Sem CRON_SECRET configurado, a rota fica fechada (401)."""
    esperado = os.getenv("CRON_SECRET", "")
    if not esperado or not recebido or not hmac.compare_digest(recebido.encode(), esperado.encode()):
        logger.warning("[cron] disparo manual recusado: segredo ausente ou inválido")   # nunca loga o valor
        raise HTTPException(401, "Não autorizado.")


def _rodar(conn) -> None:
    try:
        cron.executar("manual", lock_conn=conn)
    except Exception:   # thread: o erro vai para o log e para cron_runs
        logger.exception("[cron] execução manual falhou")


@router.post("/cron/conciliacao", status_code=202)
def disparar_conciliacao(x_cron_secret: str | None = Header(None)) -> dict:
    """Dispara o cron agora. 202 = começou (acompanhe em cron_runs); 409 = desligado ou já rodando."""
    _exigir_segredo(x_cron_secret)
    if not cron._env_bool("CRON_ENABLED"):
        raise HTTPException(409, "Cron desligado (CRON_ENABLED=false).")
    conn = cron.tentar_lock()   # na requisição: quem chamou fica sabendo na hora se já há uma execução
    if conn is None:
        raise HTTPException(409, "A conciliação já está em execução.")
    threading.Thread(target=_rodar, args=(conn,), daemon=True, name="cron-conciliacao-manual").start()
    logger.info("[cron] execução manual iniciada")
    return {"status": "iniciado", "triggered_by": "manual"}
