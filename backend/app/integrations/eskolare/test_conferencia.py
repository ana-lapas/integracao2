"""Testes da conferência de responsáveis (função pura) e da lista de customers."""
from unittest.mock import patch

import pytest

from app.integrations.eskolare import conferencia, customers


def _c(nome, email="x@x.com", **kw):
    return {"eskolare_uid": "u", "full_name": nome, "email": email, "status": "granted", **kw}


def _um(nome, fontes, email="x@x.com"):
    return conferencia.conferir([_c(nome, email)], fontes)[0]


@pytest.mark.parametrize("fontes,origem", [
    ([("sophia", "José  da SILVA", None), ("conta_azul", "JOSE DA SILVA", None)], "sophia_conta_azul"),
    ([("sophia", "jose da silva", None)], "sophia"),
    ([("conta_azul", "JOSÉ DA SILVA", None)], "conta_azul"),
    ([("sophia", "Jose da Silva Junior", None)], "eskolare"),      # nome parcial não casa
])
def test_origem_por_nome_normalizado(fontes, origem):
    r = _um("José da Silva", fontes)
    assert r["origem"] == origem
    assert (r["sophia"] is not None) == origem.startswith("sophia")


def test_sophia_por_email_quando_o_nome_nao_bate():
    r = _um("Ana", [("sophia", "Maria", "x@x.com")], email=" X@x.com ")
    assert r["sophia"] == {"nome": "Maria", "por": "email"} and r["origem"] == "sophia"


def test_usa_o_nome_do_pedido():
    r = _um(None, [("pedido", "Ana Lima", "x@x.com"), ("conta_azul", "ANA LIMA", None)])
    assert r["nome_pedido"] == "Ana Lima" and r["conta_azul"] == {"nome": "ANA LIMA"}


def test_sem_nome_e_sem_email_nao_casa_com_vazios():
    r = _um(None, [("sophia", "", ""), ("sophia", None, None), ("conta_azul", " ", None), ("pedido", None, "")], email=None)
    assert r["origem"] == "eskolare" and r["contato_ca"] is None


def test_contato_do_envio_manual_tem_prioridade():
    auto = ("automatico", "ANA", None)
    assert _um("Ana", [auto])["contato_ca"] == {"nome": "ANA", "origem": "automatico"}
    r = _um("Ana", [auto, ("manual", "Ana CA", "x@x.com")])
    assert r["contato_ca"] == {"nome": "Ana CA", "origem": "manual"}
    # existir na conta de produção não significa vínculo na conta atual
    assert _um("Ana", [("conta_azul", "ANA", None)])["contato_ca"] is None


def test_nunca_consulta_cpf():
    sql = conferencia._sql_fontes().lower()
    assert "cpf" not in sql and "tax_document" not in sql and "contato_uuid" not in sql


def test_listar_customers_filtra_pagina_e_resume():
    linhas = [_c("Ágata", "a@x.com"), _c("Bruno", "b@x.com"), _c(None, "c@x.com")]
    fontes = [("sophia", "agata", None), ("pedido", "Carla", "c@x.com"), ("manual", "B", "b@x.com")]
    with patch.object(customers, "SessionLocal") as sl, patch.object(customers, "carregar_fontes", return_value=fontes):
        sl.return_value.__enter__.return_value.execute.return_value.mappings.return_value.all.return_value = linhas

        def emails(**kw):
            return [c["email"] for c in customers.listar_customers(**{"limit": 50, "offset": 0, **kw})["items"]]
        assert emails(search="AGATA") == ["a@x.com"]
        assert emails(search="carla") == ["c@x.com"]              # nome só no pedido
        assert emails(origem="eskolare") == ["b@x.com", "c@x.com"]
        assert emails(status="outro") == []
        r = customers.listar_customers(1, 1, origem="eskolare")
    assert r["total"] == 2 and [c["email"] for c in r["items"]] == ["c@x.com"]
    assert r["resumo"] == {"total": 3, "por_origem": {"sophia": 1, "eskolare": 2}, "vinculados": 1}
