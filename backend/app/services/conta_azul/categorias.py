"""RN-06: produto da Eskolare → categoria do Conta Azul, a partir do mapeamento feito na tela Produtos."""
import logging

from sqlalchemy import text

from app.database import engine
from .configuracoes import obter_configuracao_atual
from .settings import tabela

logger = logging.getLogger(__name__)

# {"uid": {uid: categoria}, "titulo": {titulo: categoria}} — fica na memória do processo.
# Invalidado no PATCH de produtos e recarregado no início de cada sync.
_CACHE_CATEGORIAS: dict[str, dict[str, str]] | None = None


def carregar_mapa_categorias() -> dict[str, dict[str, str]]:
    """Produtos já mapeados, numa única query."""
    global _CACHE_CATEGORIAS
    if _CACHE_CATEGORIAS is not None:
        return _CACHE_CATEGORIAS
    with engine.connect() as conn:
        rows = conn.execute(text(
            f"SELECT eskolare_uid, title, conta_azul_uuid FROM {tabela('eskolare_products')} "
            "WHERE conta_azul_uuid IS NOT NULL"
        )).all()
    mapa = {"uid": {str(r.eskolare_uid): r.conta_azul_uuid for r in rows},
            "titulo": {r.title: r.conta_azul_uuid for r in rows}}
    _CACHE_CATEGORIAS = mapa
    logger.info("[CATEGORIA] cache carregado com %d produtos mapeados", len(rows))
    return mapa


def invalidar_cache_categorias() -> None:
    """Chamar sempre que o mapeamento mudar no banco."""
    global _CACHE_CATEGORIAS
    _CACHE_CATEGORIAS = None


def obter_categoria_padrao() -> str:
    """Categoria de fallback definida em Configurações."""
    cfg = obter_configuracao_atual()
    if cfg and cfg["categoria"]:
        return cfg["categoria"]
    raise ValueError("Nenhuma categoria padrão configurada. Defina em Configurações.")


def obter_uuid_produto_eskolare(titulo_produto: str, uid: str | None = None,
                                padrao: str | None = None) -> tuple[str, bool]:
    """RN-06: (categoria, mapeado). Busca por uid, depois por título exato, depois a padrão.

    O uid vem primeiro porque a Eskolare renomeia o mesmo produto a cada ano
    (ex.: "Agenda Escolar ... 2024" → "... 2025").
    """
    mapa = carregar_mapa_categorias()
    achada = mapa["uid"].get(str(uid)) or mapa["titulo"].get(titulo_produto)
    if achada:
        return achada, True
    logger.info("[CATEGORIA] produto '%s' não mapeado; usando a padrão", titulo_produto)
    return padrao or obter_categoria_padrao(), False
