"""Testes de vinculos.py (sem banco real, sem CA real)."""
from unittest.mock import patch

import pytest

from app.services.conta_azul import vinculos


@pytest.mark.parametrize("email,nome,esperado", [
    (" Ana@X.com ", "Ana Lima", "ana@x.com"),
    (None, " José  da Silva ", "JOSE DA SILVA"),
    ("", "Ana", "ANA"),
    (None, None, None),
])
def test_chave_cliente(email, nome, esperado):
    assert vinculos.chave_cliente(email, nome) == esperado


@pytest.mark.parametrize("corpo", [
    {"items": [{"id": "c1", "nome": "Ana", "documento": "123.456.789-01", "email": "a@x"}, {"nome": "sem id"}]},
    {"itens": [{"id": "c1", "nome": "Ana", "cpf": "12345678901", "email": "a@x"}]},
])
def test_busca_mascara_documento(corpo):
    with patch.object(vinculos, "_request") as req:
        req.return_value.json.return_value = corpo
        assert vinculos.buscar_contatos_ca(" ana ") == [{"id": "c1", "nome": "Ana", "email": "a@x", "documento": "•••8901"}]
    assert req.call_args.kwargs["params"]["busca"] == "ana"


def test_busca_sem_resultado():
    with patch.object(vinculos, "_request") as req:      # formato real da conta sem contatos
        req.return_value.json.return_value = {"totalItems": 0, "items": None}
        assert vinculos.buscar_contatos_ca("ana") == []


@pytest.fixture
def sessao():
    with patch.object(vinculos, "SessionLocal") as sl, \
         patch.object(vinculos, "tabela", side_effect=lambda n: f"public.{n}_dev"):
        yield sl.return_value.__enter__.return_value


def test_salvar_usa_a_chave_do_pedido_e_a_tabela_do_ambiente(sessao):
    cliente = {"eskolare_uid": "p", "customer_name": "Ana", "customer_email": "Ana@X.com"}
    vinculo = {"id": "c1", "nome": "Ana CA"}
    sessao.execute.return_value.mappings.return_value.first.side_effect = [cliente, cliente, vinculo]
    r = vinculos.salvar_vinculo("p", "c1", "Ana CA")
    sql, params = sessao.execute.call_args_list[1].args
    assert "eskolare_customer_contato_ca_dev" in str(sql) and "ON CONFLICT (chave)" in str(sql)
    assert params == {"c": "ana@x.com", "id": "c1", "nome": "Ana CA"}
    sessao.commit.assert_called_once()
    assert r == {"customer_name": "Ana", "customer_email": "Ana@X.com", "vinculo": vinculo}


def test_pagamento_inexistente_ou_sem_pedido(sessao):
    primeiro = sessao.execute.return_value.mappings.return_value.first
    primeiro.return_value = None
    with pytest.raises(vinculos.RegistroNaoEncontradoError):
        vinculos.obter_vinculo("p")
    primeiro.return_value = {"customer_name": None, "customer_email": None}
    with pytest.raises(ValueError):
        vinculos.salvar_vinculo("p", "c", "n")
    sessao.commit.assert_not_called()


@pytest.mark.parametrize("origem,tabela", [("payments", "eskolare_payments"), ("orders", "eskolare_orders"),
                                           ("customers", "eskolare_customers")])
def test_mesma_chave_em_qualquer_origem(sessao, origem, tabela):
    sessao.execute.return_value.mappings.return_value.first.side_effect = [
        {"customer_name": "Ana", "customer_email": "Ana@X.com"}, None]
    assert vinculos.obter_vinculo("u", origem)["vinculo"] is None
    cliente, vinculo = sessao.execute.call_args_list
    assert f"public.{tabela}" in str(cliente.args[0]) and vinculo.args[1] == {"c": "ana@x.com"}
