"""Configurações do Conta Azul: conta financeira e categoria padrão + lista de categorias.

As chamadas ao CA aqui são só de leitura e disparadas por clique na tela de
Configurações; por isso funcionam também com CONTA_AZUL_DRY_RUN=true.
"""
import logging
from typing import Any

from sqlalchemy import text

from app.database import engine
from .receitas import _itens, _normalizar_chave, _request
from .settings import tabela

logger = logging.getLogger(__name__)

TAMANHO_PAGINA = 50
MAX_PAGINAS = 100


def _listar_paginado(path: str, servico: str, params: dict[str, Any]) -> list[dict]:
    """Todas as páginas como [{id, nome}]. Para em página vazia ou sem nenhum id novo."""
    itens: dict[str, str] = {}
    for pagina in range(1, MAX_PAGINAS + 1):
        resp = _request("GET", path, servico=servico,
                        params={**params, "pagina": pagina, "tamanho_pagina": TAMANHO_PAGINA})
        novos = {i["id"]: i["nome"] for i in _itens(resp.json()) if i.get("id") and i.get("nome")}
        if not novos.keys() - itens.keys():
            break
        itens.update(novos)
    return [{"id": k, "nome": v} for k, v in itens.items()]


def listar_contas_financeiras_ca() -> list[dict]:
    """Contas financeiras ativas, direto do CA: [{id, nome}]."""
    return _listar_paginado("/v1/conta-financeira", "listar_contas_financeiras", {"apenas_ativo": True})


def obter_configuracao_atual() -> dict | None:
    """{id, conta_financeira, categoria} do ambiente atual, ou None se ainda não configurado."""
    with engine.connect() as conn:
        row = conn.execute(text(
            f"SELECT id, conta_financeira, categoria FROM {tabela('conta_azul_config')} ORDER BY id DESC LIMIT 1"
        )).mappings().first()
    return dict(row) if row else None


def listar_categorias() -> list[dict]:
    """Categorias de receita já sincronizadas: [{id, nome}], sem repetir UUID.

    A tabela pode ter vários nomes para a mesma categoria (apelidos do Sophia):
    vale o nome gravado por último.
    """
    with engine.connect() as conn:
        rows = conn.execute(text(f"""
            SELECT id, nome FROM (
                SELECT DISTINCT ON (uuid_conta_azul) uuid_conta_azul AS id,
                       COALESCE(NULLIF(categoria_conta_azul, ''), nome_sophia) AS nome
                FROM {tabela('mapeamento_categorias')}
                WHERE uuid_conta_azul NOT IN ('', 'PENDENTE_VINCULAR')
                ORDER BY uuid_conta_azul, criado_em DESC NULLS LAST
            ) c ORDER BY nome
        """)).mappings().all()
    return [dict(r) for r in rows]


def salvar_configuracao(conta_financeira_id: str, categoria_id: str) -> None:
    """Troca a configuração vigente. DELETE + INSERT na mesma transação: ou os dois, ou nada."""
    if categoria_id not in {c["id"] for c in listar_categorias()}:
        raise ValueError("Categoria desconhecida. Sincronize as categorias do Conta Azul.")
    destino = tabela("conta_azul_config")
    with engine.begin() as conn:
        conn.execute(text(f"DELETE FROM {destino}"))
        conn.execute(text(f"INSERT INTO {destino} (conta_financeira, categoria) VALUES (:conta, :cat)"),
                     {"conta": conta_financeira_id, "cat": categoria_id})
    logger.info("[CONFIG] configuração do Conta Azul atualizada")


def sincronizar_categorias_ca() -> int:
    """Copia as categorias de RECEITA do CA para a tabela local. Retorna quantas.

    A chave da tabela é o nome normalizado. Se o CA tiver duas categorias com o
    mesmo nome, a última fica com o nome puro (como no legado) e as demais
    recebem um sufixo, para nenhuma sumir da lista.
    """
    cats = _listar_paginado("/v1/categorias", "listar_categorias", {"tipo": "RECEITA"})
    if not cats:
        logger.warning("[CONFIG] o Conta Azul não retornou categorias de receita")
        return 0
    por_nome: dict[str, dict] = {}
    for c in cats:
        chave = _normalizar_chave(c["nome"])[:240]
        if chave in por_nome:
            anterior = por_nome[chave]
            por_nome[f"{chave} ({anterior['id'][:8]})"] = anterior
        por_nome[chave] = c
    with engine.begin() as conn:
        conn.execute(text(f"""
            INSERT INTO {tabela('mapeamento_categorias')} (nome_sophia, uuid_conta_azul, categoria_conta_azul)
            VALUES (:chave, :uuid, :nome)
            ON CONFLICT (nome_sophia) DO UPDATE SET
                uuid_conta_azul = EXCLUDED.uuid_conta_azul,
                categoria_conta_azul = EXCLUDED.categoria_conta_azul,
                criado_em = NOW()
        """), [{"chave": k, "uuid": c["id"], "nome": c["nome"][:255]} for k, c in por_nome.items()])
    logger.info("[CONFIG] %d categorias sincronizadas", len(cats))
    return len(cats)
