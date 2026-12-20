"""Router da conciliação Eskolare (só leitura). Regras em services/conciliacao_eskolare.py."""
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.security import require_auth
from app.services import conciliacao_eskolare as conciliacao

router = APIRouter(prefix="/api/v1/conciliacao-eskolare", tags=["conciliacao"], dependencies=[Depends(require_auth)])


@router.get("/pagamentos")
def listar_pagamentos(
    busca: str | None = Query(None, max_length=100),
    recon_status: list[str] | None = Query(None),
    batch_status: list[str] | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict:
    """Pagamentos com as parcelas dentro e o status de conciliação de cada nível. Cache de 60 s."""
    return conciliacao.listar(busca=busca, recon_status=recon_status, batch_status=batch_status,
                              offset=offset, limit=limit)


@router.get("/pagamentos/{code}")
def contexto_pagamento(code: str) -> dict:
    """Painel lateral: cliente, forma de pagamento, datas e divergência (soma das parcelas − total)."""
    contexto = conciliacao.contexto_pagamento(code)
    if contexto is None:
        raise HTTPException(404, "Pagamento não encontrado.")
    return contexto


@router.get("/parcelas/{batch_uid}/{installment}/transacoes")
def transacoes(batch_uid: UUID, installment: int) -> dict:
    """Transações de uma parcela (expansão da linha). Buscadas só quando a linha abre."""
    return {"results": conciliacao.transacoes_parcela(str(batch_uid), installment)}
