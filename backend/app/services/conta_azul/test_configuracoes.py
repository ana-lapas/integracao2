"""Testes de configuracoes.py e categorias.py (sem banco real, sem CA real)."""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
import pytest

from app.services.conta_azul import categorias, configuracoes as cfg


@pytest.fixture(autouse=True)
def limpa_cache():
    categorias.invalidar_cache_categorias()
    yield
    categorias.invalidar_cache_categorias()


def _paginas(*paginas):
    return [httpx.Response(200, json={"itens": [{"id": i, "nome": n, "x": 1} for i, n in p]}) for p in paginas]


def test_paginacao_junta_todas_as_paginas():
    with patch.object(cfg, "_request", side_effect=_paginas([("1", "A")], [("2", "B")], [])) as req:
        assert cfg.listar_contas_financeiras_ca() == [{"id": "1", "nome": "A"}, {"id": "2", "nome": "B"}]
    assert [c.kwargs["params"]["pagina"] for c in req.call_args_list] == [1, 2, 3]


def test_paginacao_para_se_api_repetir_a_mesma_pagina():
    with patch.object(cfg, "_request", side_effect=_paginas([("1", "A")], [("1", "A")])) as req:
        assert len(cfg.listar_contas_financeiras_ca()) == 1
    assert req.call_count == 2


def test_sincronizar_categorias_preserva_nomes_repetidos():
    engine = MagicMock()
    with patch.object(cfg, "_request", side_effect=_paginas(
            [("aaaaaaaa-1", "Uniformes"), ("bbbbbbbb-2", "UNIFORMES"), ("c", "Matrícula")], [])), \
         patch.object(cfg, "engine", engine):
        assert cfg.sincronizar_categorias_ca() == 3
    linhas = engine.begin.return_value.__enter__.return_value.execute.call_args.args[1]
    assert {l["chave"]: l["uuid"] for l in linhas} == {
        "UNIFORMES": "bbbbbbbb-2", "UNIFORMES (aaaaaaaa)": "aaaaaaaa-1", "MATRICULA": "c"}


def test_salvar_configuracao_apaga_e_insere_na_mesma_transacao():
    engine = MagicMock()
    with patch.object(cfg, "engine", engine), patch.object(cfg, "listar_categorias", return_value=[{"id": "cat"}]):
        cfg.salvar_configuracao("conta", "cat")
    engine.begin.assert_called_once()
    sqls = [str(c.args[0]) for c in engine.begin.return_value.__enter__.return_value.execute.call_args_list]
    assert sqls[0].startswith("DELETE") and sqls[1].startswith("INSERT")


def test_salvar_configuracao_recusa_categoria_desconhecida():
    engine = MagicMock()
    with patch.object(cfg, "engine", engine), patch.object(cfg, "listar_categorias", return_value=[]):
        with pytest.raises(ValueError):
            cfg.salvar_configuracao("conta", "cat")
    engine.begin.assert_not_called()


def test_categoria_por_uid_depois_titulo_depois_padrao():
    engine = MagicMock()
    engine.connect.return_value.__enter__.return_value.execute.return_value.all.return_value = [
        SimpleNamespace(eskolare_uid="u1", title="Agenda 2025", conta_azul_uuid="cat-agenda")]
    with patch.object(categorias, "engine", engine):
        obter = categorias.obter_uuid_produto_eskolare
        assert obter("Agenda 2024", "u1", "pad") == ("cat-agenda", True)     # renomeado: vale o uid
        assert obter("Agenda 2025", "outro", "pad") == ("cat-agenda", True)
        assert obter("Bermuda", "u9", "pad") == ("pad", False)
        assert engine.connect.call_count == 1                               # cache
        categorias.invalidar_cache_categorias()
        obter("Bermuda", "u9", "pad")
        assert engine.connect.call_count == 2
