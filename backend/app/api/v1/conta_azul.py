"""Router FastAPI do Conta Azul (ver SPEC_CONTA_AZUL.md).

Auth por rota (não no router): o /callback é aberto pelo navegador vindo do
Conta Azul, sem o JWT do Supabase — ele é protegido pelo `state` de uso único.
"""
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse, StreamingResponse
from pydantic import BaseModel, Field, model_validator

from app.api.v1.erros_ca import erros_ca as _erros_ca, mensagem_ca as _mensagem_ca
from app.core.security import require_auth
from app.services.baixas import fila as fila_baixas, worker as baixas
from app.services.conta_azul import auth, configuracoes, contatos
from app.services.conta_azul.receitas import ContaAzulApiError
from app.services.conta_azul.settings import get_settings
from app.services.conta_azul.sync import (
    AcaoInvalidaError, PagamentoNaoEncontradoError, SyncEmAndamentoError, ignorar_payment, listar_escolhas, mensagem_erro, restaurar_payment, resumo_status,
    sync_conta_azul, sync_conta_azul_stream,
)

logger = logging.getLogger(__name__)
SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}

router = APIRouter(prefix="/api/v1/conta-azul", tags=["conta-azul"])


@router.get("/status", dependencies=[Depends(require_auth)])
def status():
    """Conexão OAuth + contagens de envio. Não chama a API do CA."""
    return {**auth.status_conexao(), **resumo_status()}


@router.get("/empresa", dependencies=[Depends(require_auth)])
def empresa():
    """Empresa dona da conexão atual (consulta o CA): mostrada antes de enviar."""
    with _erros_ca():
        return contatos.empresa_conectada()


@router.get("/connect-url", dependencies=[Depends(require_auth)])
def connect_url():
    """URL de login do Conta Azul (o front navega para ela)."""
    return {"url": auth.get_authorization_url()}


@router.get("/callback")
def callback(code: str | None = None, state: str | None = None, error: str | None = None):
    """Retorno do OAuth. Valida o state, troca o code e redireciona para o Dashboard."""
    destino = f"{get_settings().frontend_url.rstrip('/')}/dashboard?conta_azul="
    if error or not code:
        logger.warning("[OAUTH] callback sem code (error=%s)", error)
        return RedirectResponse(destino + "erro", status_code=302)
    if not auth.validar_e_consumir_state_no_banco(state or ""):
        logger.warning("[OAUTH] state inválido ou expirado")
        return RedirectResponse(destino + "erro", status_code=302)
    try:
        auth.exchange_code(code)
    except Exception:
        logger.exception("[OAUTH] falha ao trocar o code")
        return RedirectResponse(destino + "erro", status_code=302)
    return RedirectResponse(destino + "sucesso", status_code=302)


@router.post("/disconnect", dependencies=[Depends(require_auth)])
def disconnect():
    """Apaga a credencial do ambiente atual. 403 em produção."""
    try:
        auth.desconectar()
    except auth.DesconexaoBloqueadaError as e:
        raise HTTPException(403, str(e)) from e
    return {"conectado": False}


@router.post("/sync/stream", dependencies=[Depends(require_auth)])
def sync_stream():
    """SSE: starting → started → progress → done | error. Cria as entradas em aberto, sem baixa."""
    return StreamingResponse(sync_conta_azul_stream(), media_type="text/event-stream", headers=SSE_HEADERS)


class BulkIn(BaseModel):
    payment_uids: list[UUID] = Field([], max_length=500)
    order_uids: list[UUID] = Field([], max_length=500)      # só pedidos sem pagamento autorizado

    @model_validator(mode="after")
    def _ao_menos_um(self):
        if not self.payment_uids and not self.order_uids:
            raise ValueError("Escolha ao menos um pagamento ou pedido.")
        return self


@router.post("/sync/bulk", dependencies=[Depends(require_auth)])
def sync_bulk(body: BulkIn):
    """SSE: envia só os pagamentos/pedidos escolhidos. `done.pulados` diz quais ficaram de fora."""
    return StreamingResponse(sync_conta_azul_stream([str(u) for u in body.payment_uids], [str(u) for u in body.order_uids]),
                             media_type="text/event-stream", headers=SSE_HEADERS)


@router.post("/sync", dependencies=[Depends(require_auth)])
def sync_bloqueante():
    """Sync bloqueante (cron/CLI). Retorna as stats finais."""
    try:
        return sync_conta_azul()
    except SyncEmAndamentoError as e:
        raise HTTPException(409, str(e)) from e
    except Exception as e:
        raise HTTPException(500, mensagem_erro(e)) from e


# --- configurações -------------------------------------------------------------------
class ConfiguracaoIn(BaseModel):
    conta_financeira_id: str = Field(min_length=1, max_length=255)
    categoria_id: str = Field(min_length=1, max_length=255)


@router.get("/categorias", dependencies=[Depends(require_auth)])
def obter_categorias_ca():
    """Categorias de RECEITA já sincronizadas: [{id, nome}]. Lê o banco, não o CA."""
    return configuracoes.listar_categorias()


@router.get("/configuracoes", dependencies=[Depends(require_auth)])
def obter_configuracoes():
    """Config atual + opções dos selects. Sem conexão com o CA: contas vazias e `aviso`."""
    contas, aviso = [], None
    try:
        contas = configuracoes.listar_contas_financeiras_ca()
    except (auth.ContaAzulAuthError, ContaAzulApiError, httpx.HTTPError) as e:
        logger.warning("[CONFIG] contas financeiras indisponíveis: %s", e)
        aviso = _mensagem_ca(e)
    return {"config": configuracoes.obter_configuracao_atual(), "contas": contas,
            "categorias": configuracoes.listar_categorias(), "aviso": aviso}


@router.post("/configuracoes", dependencies=[Depends(require_auth)])
def salvar_configuracoes(body: ConfiguracaoIn):
    """Troca a conta financeira e a categoria padrão."""
    try:
        configuracoes.salvar_configuracao(body.conta_financeira_id, body.categoria_id)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    return configuracoes.obter_configuracao_atual()


@router.post("/sync-categorias", dependencies=[Depends(require_auth)])
def sync_categorias():
    """Atualiza a lista local de categorias a partir do CA."""
    with _erros_ca():
        return {"atualizadas": configuracoes.sincronizar_categorias_ca()}


# --- pagamentos: ignorar, restaurar ---------------------------------------------
@contextmanager
def _erros_payment() -> Iterator[None]:
    """Erros de negócio das ações por pagamento → HTTP."""
    try:
        yield
    except PagamentoNaoEncontradoError as e:
        raise HTTPException(404, str(e)) from e
    except (AcaoInvalidaError, SyncEmAndamentoError) as e:
        raise HTTPException(409, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.get("/contatos", dependencies=[Depends(require_auth)])
def buscar_contatos(search: str = Query(min_length=3, max_length=100)):
    """Busca clientes no Conta Azul: [{id, nome, cpf, emails, ativo}]."""
    with _erros_ca():
        return contatos.pesquisar(search)


@router.get("/escolhas", dependencies=[Depends(require_auth)])
def escolhas():
    """RN-13: pedidos com vários pagamentos autorizados, à espera de o usuário escolher quais criar.

    A escolha usa as rotas que já existem: /sync/bulk (criar) e /payments/{uid}/ignorar (não criar).
    """
    return listar_escolhas()


# --- baixas (RN-02: só parcela sacada) ------------------------------------------------------
def _exigir_schema_baixas() -> None:
    """503 legível se a migração das baixas não rodou (em vez de UndefinedColumn → 500)."""
    if not fila_baixas.schema_pronto():
        raise HTTPException(503, fila_baixas.MSG_SCHEMA)


_BAIXAS = [Depends(require_auth), Depends(_exigir_schema_baixas)]


@router.get("/baixas", dependencies=_BAIXAS)
def resumo_baixas():
    """Contagens das baixas para o Dashboard (só banco: não chama o Conta Azul)."""
    return baixas.resumo()


@router.post("/baixas/processar", dependencies=_BAIXAS)
def processar_baixas():
    """Processa agora a fila (o laço do servidor já faz isso a cada minuto)."""
    return baixas.processar_fila()


@router.post("/baixas/tentar-de-novo", dependencies=_BAIXAS)
def tentar_baixas_de_novo():
    """Falhas definitivas voltam para a fila (depois de corrigir a causa)."""
    return {"na_fila": baixas.tentar_falhas_de_novo()}


@router.post("/payments/{uid}/ignorar", dependencies=[Depends(require_auth)])
def ignorar(uid: UUID):
    """Soft delete: o pagamento deixa de ser enviado ao CA."""
    with _erros_payment():
        ignorar_payment(str(uid))
    return {"status_envio": "IGNORADO"}


@router.post("/payments/{uid}/restaurar", dependencies=[Depends(require_auth)])
def restaurar(uid: UUID):
    """Desfaz o ignorar."""
    with _erros_payment():
        restaurar_payment(str(uid))
    return {"status_envio": "PENDENTE_ENVIO"}
