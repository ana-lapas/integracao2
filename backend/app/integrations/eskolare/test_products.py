"""Testes de products.py e das rotas novas (sem banco real, sem HTTP externo)."""
from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.integrations.eskolare import products

UID = "f4ce5c99-96e6-49dc-9ead-8d7ff6b05598"


def test_montar_params_extrai_nome_da_classe():
    assert products.montar_params({"uid": UID, "title": " Agenda ", "product_class": {"name": "Livros"}}) == {
        "uid": UID, "title": "Agenda", "product_class": "Livros"}


def test_montar_params_invalido_e_logado():
    with patch.object(products, "log_erro") as log:
        assert products.montar_params({"uid": UID, "title": ""}) is None
    log.assert_called_once()


def test_upserts_nunca_tocam_no_mapeamento():
    for sql in (products._sql_upsert_catalogo(), products._sql_completar_com_pedidos()):
        assert "conta_azul" not in sql and "ON CONFLICT (eskolare_uid)" in sql


def test_sync_junta_catalogo_e_pedidos():
    sessao = MagicMock()
    sessao.__enter__.return_value.execute.return_value.rowcount = 52
    with patch.object(products, "EskolareClient") as Client, patch.object(products, "EskolareSettings"), \
         patch.object(products, "SessionLocal", return_value=sessao), patch.object(products, "log_erro"), \
         patch.object(products, "gravar_lote", return_value=(1, 0)), \
         patch.object(products, "invalidar_cache_categorias") as invalidar:
        Client.return_value.__enter__.return_value.paginate.return_value = [
            {"uid": UID, "title": "Agenda"}, {"uid": None, "title": "sem uid"}]
        r = products.sync_products()
    assert (r["total"], r["catalogo"], r["pedidos"], r["erros"]) == (53, 1, 52, 1)
    invalidar.assert_called_once()


@pytest.fixture
def mapear():
    sessao = MagicMock()
    with patch.object(products, "SessionLocal", return_value=sessao), \
         patch.object(products, "listar_categorias", return_value=[{"id": "cat", "nome": "Uniformes"}]), \
         patch.object(products, "invalidar_cache_categorias") as invalidar:
        yield sessao.__enter__.return_value.execute, invalidar


@pytest.mark.parametrize("cat,nome", [("cat", "Uniformes"), (None, None)])
def test_mapear_grava_nome_da_lista_e_invalida_cache(mapear, cat, nome):
    execute, invalidar = mapear
    execute.return_value.mappings.return_value.first.return_value = {"eskolare_uid": UID}
    products.mapear_product(UID, cat)
    assert execute.call_args.args[1] == {"cat": cat, "nome": nome, "uid": UID}
    invalidar.assert_called_once()


def test_mapear_recusa_categoria_desconhecida(mapear):
    with pytest.raises(ValueError):
        products.mapear_product(UID, "nao-existe")
    mapear[0].assert_not_called()


def test_mapear_produto_inexistente(mapear):
    mapear[0].return_value.mappings.return_value.first.return_value = None
    with pytest.raises(products.ProdutoNaoEncontradoError):
        products.mapear_product(UID, "cat")


# --- rotas (precisam do pacote supabase, presente na imagem Docker) ------------------------
@pytest.fixture
def api():
    pytest.importorskip("supabase")
    from app.api.v1 import conta_azul, eskolare
    from app.core.security import require_auth
    app = FastAPI()
    app.include_router(eskolare.router)
    app.include_router(conta_azul.router)
    return {"app": app, "http": TestClient(app), "eskolare": eskolare, "ca": conta_azul,
            "logar": lambda: app.dependency_overrides.update({require_auth: lambda: {"sub": "u"}})}


@pytest.mark.parametrize("metodo,rota", [
    ("POST", "/api/v1/eskolare/sync/products"), ("GET", "/api/v1/eskolare/products"),
    ("PATCH", f"/api/v1/eskolare/products/{UID}"), ("GET", "/api/v1/conta-azul/categorias"),
    ("GET", "/api/v1/conta-azul/configuracoes"), ("POST", "/api/v1/conta-azul/configuracoes"),
    ("POST", "/api/v1/conta-azul/sync-categorias"),
])
def test_rotas_exigem_jwt(api, metodo, rota):
    assert api["http"].request(metodo, rota).status_code == 401


def test_patch_traduz_erros_para_http(api):
    api["logar"]()
    rota, corpo = f"/api/v1/eskolare/products/{UID}", {"conta_azul_uuid": "cat", "categoria_conta_azul": "X"}
    for erro, status in ((products.ProdutoNaoEncontradoError("x"), 404), (ValueError("x"), 422)):
        with patch.object(api["eskolare"], "mapear_product", side_effect=erro):
            assert api["http"].patch(rota, json=corpo).status_code == status
    assert api["http"].patch(rota, json={}).status_code == 422       # corpo vazio não desfaz o mapeamento


def test_configuracoes_abre_mesmo_desconectado(api):
    api["logar"]()
    cfg = api["ca"].configuracoes
    with patch.object(cfg, "listar_contas_financeiras_ca", side_effect=api["ca"].auth.ContaAzulAuthError("x")), \
         patch.object(cfg, "obter_configuracao_atual", return_value=None), \
         patch.object(cfg, "listar_categorias", return_value=[]):
        r = api["http"].get("/api/v1/conta-azul/configuracoes")
    assert r.status_code == 200 and r.json()["contas"] == [] and "desconectado" in r.json()["aviso"]


def test_sync_categorias_desconectado_nao_devolve_401(api):
    api["logar"]()
    with patch.object(api["ca"].configuracoes, "sincronizar_categorias_ca",
                      side_effect=api["ca"].auth.ContaAzulAuthError("x")):
        assert api["http"].post("/api/v1/conta-azul/sync-categorias").status_code == 409
