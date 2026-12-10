"""Router FastAPI do Conta Azul (ver SPEC_CONTA_AZUL.md).

Auth por rota (não no router): o /callback é aberto pelo navegador vindo do
Conta Azul, sem o JWT do Supabase — ele é protegido pelo `state` de uso único.
"""
import logging

import httpx
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import RedirectResponse, StreamingResponse
from pydantic import BaseModel, Field

from app.core.security import require_auth
from app.services.conta_azul import auth, configuracoes
from app.services.conta_azul.receitas import ContaAzulApiError, traduzir_erro_para_usuario
from app.services.conta_azul.settings import get_settings
from app.services.conta_azul.sync import (
    SyncEmAndamentoError, mensagem_erro, resumo_status, sync_conta_azul, sync_conta_azul_stream,
)

logger = logging.getLogger(__name__)
SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}

router = APIRouter(prefix="/api/v1/conta-azul", tags=["conta-azul"])


@router.get("/status", dependencies=[Depends(require_auth)])
def status():
    """Conexão OAuth + contagens de envio. Não chama a API do CA."""
    return {**auth.status_conexao(), **resumo_status()}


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
    """SSE: starting → started/progress (fase receitas, depois baixas) → done | error."""
    return StreamingResponse(sync_conta_azul_stream(), media_type="text/event-stream", headers=SSE_HEADERS)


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


def _mensagem_ca(exc: Exception) -> str:
    """Falha ao falar com o CA → texto para a tela."""
    if isinstance(exc, auth.ContaAzulAuthError):
        return "Conta Azul desconectado. Conecte pelo Dashboard."
    return traduzir_erro_para_usuario(exc)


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
    try:
        return {"atualizadas": configuracoes.sincronizar_categorias_ca()}
    except auth.ContaAzulAuthError as e:   # não usar 401: o front o leria como login expirado
        raise HTTPException(409, _mensagem_ca(e)) from e
    except (ContaAzulApiError, httpx.HTTPError) as e:
        raise HTTPException(502, _mensagem_ca(e)) from e
