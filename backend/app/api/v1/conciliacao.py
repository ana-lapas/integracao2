"""Router da conciliação Eskolare. Leitura em services/conciliacao_eskolare.py; ações (baixa,
reenviar, recriar) em services/conciliacao_acoes.py. O [Enviar] usa /conta-azul/sync/bulk."""
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.v1.erros_ca import erros_ca
from app.core.security import require_auth
from app.services import conciliacao_acoes as acoes
from app.services import conciliacao_eskolare as conciliacao

router = APIRouter(prefix="/api/v1/conciliacao-eskolare", tags=["conciliacao"], dependencies=[Depends(require_auth)])


@router.get("/pagamentos")
def listar_pagamentos(
    busca: str | None = Query(None, max_length=100),
    recon_status: list[str] | None = Query(None),
    batch_status: list[str] | None = Query(None),
    ca_status: list[str] | None = Query(None),
    estado: list[str] | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict:
    """Pagamentos com as parcelas dentro e o status de conciliação de cada nível. Cache de 60 s."""
    return conciliacao.listar(busca=busca, recon_status=recon_status, batch_status=batch_status, ca_status=ca_status, estado=estado,
                              offset=offset, limit=limit)


@router.get("/pagamentos/{code}")
def contexto_pagamento(code: str) -> dict:
    """Painel lateral: cliente, forma de pagamento, datas e divergência (soma das parcelas − total)."""
    contexto = conciliacao.contexto_pagamento(code)
    if contexto is None:
        raise HTTPException(404, "Pagamento não encontrado.")
    return contexto


@router.get("/parcelas/{batch_uid}/transacoes")
def transacoes_grupo(batch_uid: UUID, installment: list[int] = Query(..., min_length=1, max_length=60)) -> dict:
    """Transações das parcelas de um grupo, numa chamada (expansão lazy). {"results": {"1": [...], "2": [...]}}."""
    return {"results": conciliacao.transacoes_parcelas(str(batch_uid), installment)}


@router.get("/parcelas/{batch_uid}/{installment}/transacoes")
def transacoes(batch_uid: UUID, installment: int) -> dict:
    """Transações de uma parcela (expansão da linha). Buscadas só quando a linha abre."""
    return {"results": conciliacao.transacoes_parcela(str(batch_uid), installment)}


def _acao(fn, *args) -> dict:
    """Erros das ações → HTTP: estado não permite 409, não existe 404, falha do CA 502/409."""
    try:
        with erros_ca():
            return fn(*args)
    except acoes.AcaoInvalidaError as e:
        raise HTTPException(409, str(e)) from e
    except acoes.NaoEncontradoError as e:
        raise HTTPException(404, str(e)) from e


@router.post("/parcelas/{batch_uid}/{installment}/baixar")
def baixar(batch_uid: UUID, installment: int) -> dict:
    """[Dar baixa] (RN-16): põe a baixa na fila e processa já. Devolve job_id para o polling."""
    return _acao(acoes.baixar, str(batch_uid), installment)


@router.post("/parcelas/{batch_uid}/{installment}/reenviar")
def reenviar(batch_uid: UUID, installment: int) -> dict:
    """[Reenviar]: job_id, "ja_feito", "enviar" (usar o envio) ou "entrada_apagada" (oferecer Recriar)."""
    return _acao(acoes.reenviar, str(batch_uid), installment)


@router.post("/pagamentos/{code}/recriar")
def recriar(code: str) -> dict:
    """[Recriar entrada] (RN-17): só com as parcelas confirmadas como apagadas no CA."""
    return _acao(acoes.recriar, code)


@router.get("/jobs/{job_id}")
def status_job(job_id: int) -> dict:
    """Polling do botão: estado do job e da parcela."""
    job = acoes.status_job(job_id)
    if job is None:
        raise HTTPException(404, "Job não encontrado.")
    return job
