"""Router FastAPI para Eskolare. Todas as rotas exigem JWT do Supabase."""
from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.core.security import require_auth
from app.integrations.eskolare.customer_sync import (
    mensagem_erro, sync_customers, sync_customers_stream, verificar_sync_velho,
)
from app.integrations.eskolare.customers import listar_customers
from app.integrations.eskolare.order_sync import sync_orders, sync_orders_stream
from app.integrations.eskolare.orders import listar_orders
from app.integrations.eskolare.payment_sync import sync_payments, sync_payments_stream
from app.integrations.eskolare.payments import listar_payments
from app.integrations.eskolare.transactions import sync_transactions, sync_transactions_stream
from app.integrations.eskolare.products import (
    ProdutoNaoEncontradoError, listar_products, mapear_product, sync_products,
)

SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}

router = APIRouter(prefix="/api/v1/eskolare", tags=["eskolare"], dependencies=[Depends(require_auth)])


@router.get("/customers")
def list_customers(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    status: str | None = Query(None, max_length=50),
    search: str | None = Query(None, max_length=100),
    origem: Literal["sophia_conta_azul", "sophia", "conta_azul", "eskolare"] | None = None,
):
    """Lista customers (paginado + filtros), com a conferência no Sophia e no Conta Azul."""
    return listar_customers(limit=limit, offset=offset, status=status, search=search, origem=origem)


@router.post("/sync/customers")
def sync_customers_endpoint():
    """Sync bloqueante (cron/CLI). Retorna stats finais."""
    try:
        return sync_customers()
    except Exception as e:
        raise HTTPException(500, mensagem_erro(e)) from e


@router.post("/sync/customers/stream")
def sync_customers_stream_endpoint():
    """SSE: eventos starting/started/progress/done/error (ver SPEC_CUSTOMERS.md)."""
    return StreamingResponse(
        sync_customers_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/sync/health")
def sync_health():
    """Retorna se o último sync de customers está velho (> 6h)."""
    return {
        "func_name": "eskolare_customers",
        "velho": verificar_sync_velho(limite_horas=6),
        "limite_horas": 6,
    }


# --- orders ------------------------------------------------------------------------
@router.get("/orders")
def list_orders(
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    status: list[str] | None = Query(None, max_length=20),   # ?status=a&status=b
    cycle: int | None = Query(None, ge=2000, le=2100),
    search: str | None = Query(None, max_length=100),
    date_from: date | None = None,
    date_to: date | None = None,
):
    """Lista orders sincronizados (paginado + filtros) e o resumo para os cards."""
    return listar_orders(limit=limit, offset=offset, status=status, cycle=cycle,
                         search=search, date_from=date_from, date_to=date_to)


@router.post("/sync/orders")
def sync_orders_endpoint():
    """Sync bloqueante (cron/CLI). Retorna stats finais."""
    try:
        return sync_orders()
    except Exception as e:
        raise HTTPException(500, mensagem_erro(e)) from e


@router.post("/sync/orders/stream")
def sync_orders_stream_endpoint():
    """SSE: eventos starting/started/progress/done/error (ver SPEC_ORDERS.md)."""
    return StreamingResponse(sync_orders_stream(), media_type="text/event-stream", headers=SSE_HEADERS)



# --- payments ----------------------------------------------------------------------
@router.get("/payments")
def list_payments(
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    status: list[str] | None = Query(None, max_length=20),   # ?status=a&status=b
    order_number: str | None = Query(None, max_length=100),
    search: str | None = Query(None, max_length=100),
    date_from: date | None = None,                          # filtra date_paid
    date_to: date | None = None,
    ignorados: bool = False,                                # True = só os ignorados (soft delete)
):
    """Lista payments sincronizados (paginado + filtros) e o resumo para os cards."""
    return listar_payments(limit=limit, offset=offset, status=status, order_number=order_number,
                           search=search, date_from=date_from, date_to=date_to, ignorados=ignorados)


@router.post("/sync/payments")
def sync_payments_endpoint():
    """Sync bloqueante (cron/CLI). Retorna stats finais."""
    try:
        return sync_payments()
    except Exception as e:
        raise HTTPException(500, mensagem_erro(e)) from e


@router.post("/sync/payments/stream")
def sync_payments_stream_endpoint():
    """SSE: eventos starting/started/progress/done/error (ver SPEC_PAYMENTS.md)."""
    return StreamingResponse(sync_payments_stream(), media_type="text/event-stream", headers=SSE_HEADERS)


# --- transações financeiras (saques → baixa no Conta Azul, RN-14) ---------------------
@router.post("/sync/transactions")
def sync_transactions_endpoint():
    """Sync bloqueante (cron/CLI). Retorna stats finais."""
    try:
        return sync_transactions()
    except Exception as e:
        raise HTTPException(500, mensagem_erro(e)) from e


@router.post("/sync/transactions/stream")
def sync_transactions_stream_endpoint():
    """SSE: starting/started/progress/done/error. No fim, as parcelas sacadas vão para a fila de baixa."""
    return StreamingResponse(sync_transactions_stream(), media_type="text/event-stream", headers=SSE_HEADERS)


# --- products (mapeamento para categorias do Conta Azul) -----------------------------
class MapeamentoProduto(BaseModel):
    conta_azul_uuid: str | None              # obrigatório no corpo; null desfaz o mapeamento
    categoria_conta_azul: str | None = None  # informativo: o nome gravado vem da lista local


@router.post("/sync/products")
def sync_products_endpoint():
    """Catálogo da Eskolare + variações vistas em pedidos. Preserva o mapeamento."""
    try:
        return sync_products()
    except Exception as e:
        raise HTTPException(500, mensagem_erro(e)) from e


@router.get("/products")
def list_products(
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    search: str | None = Query(None, max_length=100),
    status: Literal["mapeado", "pendente"] | None = None,
):
    """Lista produtos (paginado + filtros) e o resumo de mapeamento."""
    return listar_products(limit=limit, offset=offset, search=search, status=status)


@router.patch("/products/{uid}")
def map_product(uid: UUID, body: MapeamentoProduto):
    """Define a categoria do Conta Azul de um produto."""
    try:
        return mapear_product(str(uid), body.conta_azul_uuid)
    except ProdutoNaoEncontradoError as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
