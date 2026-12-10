"""Produtos da Eskolare: sync (catálogo + pedidos), listagem e mapeamento para o Conta Azul.

O catálogo da API só traz produtos "pai"/avulsos. As variações (ex.: "Bermuda -
Tamanho 06") só existem dentro dos pedidos, então a lista é completada a partir
de `eskolare_orders` — sem isso elas nunca poderiam ser mapeadas.

RN-12: re-sync NUNCA toca em conta_azul_uuid/categoria_conta_azul (mapeamento manual, usado na RN-06).
"""
import logging
import time
from typing import Any, Literal

from sqlalchemy import text

from app.database import SessionLocal
from app.services.conta_azul.categorias import invalidar_cache_categorias
from app.services.conta_azul.configuracoes import listar_categorias
from app.services.conta_azul.settings import tabela
from .client import EskolareClient
from .payments import _escape_like
from .settings import EskolareSettings
from .utils import gravar_lote, log_erro

logger = logging.getLogger("eskolare.products")

PRODUCTS_PATH = "catalog/products/"   # sem prefixo: o client já adiciona
PAGE_SIZE = 100
_COLUNAS = ("eskolare_uid, title, product_class, origem, conta_azul_uuid, "
            "categoria_conta_azul, sincronizado_em")


class ProdutoNaoEncontradoError(Exception):
    """uid inexistente na tabela de produtos."""


def _sql_upsert_catalogo() -> str:
    return f"""
        INSERT INTO {tabela('eskolare_products')} (eskolare_uid, title, product_class, origem)
        VALUES (:uid, :title, :product_class, 'catalogo')
        ON CONFLICT (eskolare_uid) DO UPDATE SET
            title = EXCLUDED.title, product_class = EXCLUDED.product_class,
            origem = 'catalogo', sincronizado_em = NOW()
    """


def _sql_completar_com_pedidos() -> str:
    """Produtos vistos em pedidos não cancelados, com o título mais recente de cada uid."""
    return f"""
        INSERT INTO {tabela('eskolare_products')} AS p (eskolare_uid, title, product_class, origem)
        SELECT DISTINCT ON (prod->>'uid')
               CAST(prod->>'uid' AS uuid), prod->>'title', prod->>'product_class', 'pedido'
        FROM public.eskolare_orders o
        CROSS JOIN LATERAL jsonb_path_query(o.groups, '$[*].lines[*].product') AS prod
        WHERE o.status <> 'canceled' AND prod->>'uid' IS NOT NULL AND COALESCE(prod->>'title', '') <> ''
        ORDER BY prod->>'uid', o.date_created DESC NULLS LAST
        ON CONFLICT (eskolare_uid) DO UPDATE SET
            title = EXCLUDED.title, product_class = EXCLUDED.product_class, sincronizado_em = NOW()
        WHERE p.origem = 'pedido'
    """


def _log_erro(servico: str, uid: str | None, payload: dict, resposta_erro: str | None = None) -> None:
    log_erro(servico, "product", uid, payload, resposta_erro)


def montar_params(raw: dict[str, Any]) -> dict[str, Any] | None:
    """Dict da API → parâmetros do UPSERT. None (e log) se faltar uid ou título."""
    uid, title = raw.get("uid"), (raw.get("title") or "").strip()
    if not uid or not title:
        _log_erro("product_invalido", uid, raw)
        return None
    classe = raw.get("product_class")
    return {"uid": uid, "title": title, "product_class": classe.get("name") if isinstance(classe, dict) else classe}


def sync_products() -> dict:
    """Sync bloqueante (poucos segundos). Retorna {total, catalogo, pedidos, erros, duracao_s}."""
    t0 = time.time()
    settings = EskolareSettings()
    with EskolareClient(settings) as client:
        raws = list(client.paginate(PRODUCTS_PATH, {"limit": PAGE_SIZE, "site": settings.institution_slug}))
    validos = [p for p in map(montar_params, raws) if p]
    gravados, erros = gravar_lote(text(_sql_upsert_catalogo()), validos, entidade="product",
                                  session_factory=SessionLocal, log_erro_fn=_log_erro)
    with SessionLocal() as s:
        pedidos = s.execute(text(_sql_completar_com_pedidos())).rowcount
        s.commit()
    invalidar_cache_categorias()   # títulos podem ter mudado
    final = {"total": gravados + pedidos, "catalogo": gravados, "pedidos": pedidos,
             "erros": erros + len(raws) - len(validos), "duracao_s": round(time.time() - t0, 2)}
    logger.info("[sync_products] concluído %s", final)
    return final


def listar_products(limit: int, offset: int, search: str | None = None,
                    status: Literal["mapeado", "pendente"] | None = None) -> dict:
    """{"total", "items", "resumo": {"total", "mapeados", "pendentes"}}. `resumo` ignora os filtros."""
    where, params = [], {"limit": limit, "offset": offset}
    if search and search.strip():
        where.append("title ILIKE :q ESCAPE '\\'")
        params["q"] = f"%{_escape_like(search.strip())}%"
    if status:
        where.append(f"conta_azul_uuid IS {'NOT NULL' if status == 'mapeado' else 'NULL'}")
    filtro = f"WHERE {' AND '.join(where)}" if where else ""
    origem = tabela("eskolare_products")
    with SessionLocal() as s:
        total = s.execute(text(f"SELECT COUNT(*) FROM {origem} {filtro}"), params).scalar_one()
        rows = s.execute(text(f"SELECT {_COLUNAS} FROM {origem} {filtro} "
                              "ORDER BY title, eskolare_uid LIMIT :limit OFFSET :offset"), params).mappings().all()
        r = s.execute(text(f"SELECT COUNT(*) AS total, COUNT(conta_azul_uuid) AS mapeados FROM {origem}")).one()
    return {"total": total, "items": [dict(x) for x in rows],
            "resumo": {"total": r.total, "mapeados": r.mapeados, "pendentes": r.total - r.mapeados}}


def mapear_product(uid: str, conta_azul_uuid: str | None) -> dict:
    """Grava a categoria do produto (None desfaz) e invalida o cache usado pelo sync do CA.

    O nome gravado é o da lista local de categorias, para nunca divergir do UUID.
    ValueError se a categoria não existe; ProdutoNaoEncontradoError se o uid não existe.
    """
    nome = None
    if conta_azul_uuid is not None:
        nome = next((c["nome"] for c in listar_categorias() if c["id"] == conta_azul_uuid), None)
        if nome is None:
            raise ValueError("Categoria desconhecida. Sincronize as categorias do Conta Azul.")
    with SessionLocal() as s:
        row = s.execute(text(f"""
            UPDATE {tabela('eskolare_products')}
            SET conta_azul_uuid = :cat, categoria_conta_azul = :nome, updated_at = NOW()
            WHERE eskolare_uid = CAST(:uid AS uuid) RETURNING {_COLUNAS}
        """), {"cat": conta_azul_uuid, "nome": nome, "uid": uid}).mappings().first()
        s.commit()
    if row is None:
        raise ProdutoNaoEncontradoError("Produto não encontrado.")
    invalidar_cache_categorias()
    return dict(row)
