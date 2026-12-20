"""Baixa de parcela no Conta Azul (RN-02). Rotas verificadas na conta de teste em 2026-12-19.

Só o worker (services/baixas/worker.py) dá baixa, e só para parcela já SACADA. A conciliação só
CONSULTA (baixa_existente, parcela_existe) para diagnosticar um erro (RN-16, RN-17).
"""
import logging

from .receitas import EVENTOS, ContaAzulApiError, ResultadoIncertoError, _itens, _request

logger = logging.getLogger(__name__)


def parcela_existe(parcela_id: str) -> bool:
    """A parcela ainda existe no CA? 404 = apagada lá (o GET da baixa não serve: devolve [] mesmo assim)."""
    try:
        _request("GET", f"{EVENTOS}/parcelas/{parcela_id}", servico="consultar_parcela")
    except ContaAzulApiError as exc:
        if exc.status_code == 404:
            return False
        raise
    return True


def baixa_existente(parcela_id: str) -> str | None:
    """Id de uma baixa que a parcela já tem: de um envio anterior ou feita à mão no CA."""
    resp = _request("GET", f"{EVENTOS}/parcelas/{parcela_id}/baixa", servico="consultar_baixa")
    return next((b.get("id") for b in _itens(resp.json()) if b.get("id")), None)


def criar_baixa(parcela_id: str, payload: dict) -> str:
    """POST da baixa. Sem id na resposta → consulta; ainda sem id → ResultadoIncertoError."""
    resp = _request("POST", f"{EVENTOS}/parcelas/{parcela_id}/baixa", servico="criar_baixa", json_body=payload)
    try:
        baixa_id = resp.json().get("id")
    except (ValueError, AttributeError):
        baixa_id = None
    baixa_id = baixa_id or baixa_existente(parcela_id)
    if not baixa_id:
        raise ResultadoIncertoError(f"Conta Azul não confirmou a baixa da parcela {parcela_id}.")
    logger.info("[baixa] parcela=%s baixa=%s", parcela_id, baixa_id)
    return baixa_id
