"""Testes do repositório de orders (sem HTTP, sem banco real).

Fixture: estrutura REAL da order 968638755991-01 (List Orders, full_details=true)
com dados pessoais ANONIMIZADOS (nomes, CPF, e-mail, telefone, endereço, cartão).
"""
import json
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.integrations.eskolare import orders

FIXTURE = Path(__file__).parent / "fixtures" / "order_968638755991.json"


@pytest.fixture
def raw() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _sessao_mock(MockSession) -> MagicMock:
    sess = MagicMock()
    MockSession.return_value.__enter__.return_value = sess
    return sess


# --- mapper ------------------------------------------------------------------------
def test_mapper_converte_tipos_e_customer(raw):
    p = orders.montar_params(raw)

    assert p["order_number"] == "968638755991-01"
    assert p["customer_name"] == "Maria Fictícia da Silva Teste"
    assert p["customer_cpf"] == "52998224725"                   # sem máscara
    assert p["customer_email"] == "responsavel.teste@example.com"  # strip + lower
    assert p["customer_phone"] == "5567999990000"               # 55 + 67 + 999990000
    assert p["cycle"] == 2026 and isinstance(p["cycle"], int)   # "2026" → int
    assert p["total"] == Decimal("94.80")                       # "94.80" → Decimal
    assert p["subtotal_price"] == Decimal("94.80") and p["discount_amount"] == Decimal("0.00")
    assert p["external_id"] is None                             # "" → None
    assert p["status"] == "invoiced" and p["is_reverted"] is False


def test_site_slug_e_do_seller_nao_do_subdomain(raw):
    p = orders.montar_params(raw)
    assert p["site_slug"] == "colegio-nossa-senhora-das-gracas-ms"
    assert p["site_subdomain"] == "nossasenhoradasgracas-ms"


def test_site_slug_usa_padrao_sem_seller(raw):
    raw.pop("seller")
    assert orders.montar_params(raw, site_slug_padrao="slug-padrao")["site_slug"] == "slug-padrao"


def test_groups_salvo_como_jsonb_com_alunos(raw):
    groups = json.loads(orders.montar_params(raw)["groups"])
    assert len(groups) == 2
    assert groups[0]["enrollment"]["student"]["first_name"] == "Aluno Um"
    assert groups[1]["lines"][0]["selling_price"] == "59.90"


def test_customer_uid_e_aluno_ficam_null(raw):
    p = orders.montar_params(raw)
    sql = orders._UPSERT_SQL.text
    for col in ("customer_uid", "student_uid", "student_name"):
        assert col not in p and col not in sql


def test_upsert_nao_sobrescreve_estado_do_conta_azul():
    sql = orders._UPSERT_SQL.text
    for col in ("status_envio", "tentativas_envio", "mensagem_erro", "conta_azul_"):
        assert col not in sql
    assert "ON CONFLICT (eskolare_uid) DO UPDATE" in sql


def test_payments_sem_dados_de_cartao_nem_ip(raw):
    pagamento = json.loads(orders.montar_params(raw)["payments"])[0]
    assert pagamento["funding_instrument"] is None
    assert pagamento["customer_ip_address"] is None
    assert pagamento["payment_gateway_data"] == {}
    assert "TITULAR FICTICIO" not in orders.montar_params(raw)["payments"]
    # o que a conciliação usa continua lá
    assert pagamento["installments"] == 3 and pagamento["total"] == "94.80"
    assert pagamento["payment_method"]["group"] == "credit_card"


@pytest.mark.parametrize("valor, esperado", [("", None), (None, None), ("abc", None), ("12.5", Decimal("12.5"))])
def test_decimal_seguro(valor, esperado):
    assert orders._decimal(valor) == esperado


@pytest.mark.parametrize("valor, esperado", [("2026", 2026), (" 2025 ", 2025), ("", None), (None, None), ("x", None)])
def test_int_seguro(valor, esperado):
    assert orders._int(valor) == esperado


# --- escrita -----------------------------------------------------------------------
def test_upsert_order_valido(raw):
    with patch.object(orders, "SessionLocal") as MockSession:
        sess = _sessao_mock(MockSession)
        assert orders.upsert_order(raw) is True
    sess.execute.assert_called_once()
    sess.commit.assert_called_once()


def test_upsert_order_sem_uid_e_pulado_e_logado():
    with patch.object(orders, "log_erro") as log_erro:
        assert orders.upsert_order({"order_number": "x"}) is False
    assert log_erro.call_args.args[:3] == ("order_sem_uid", "order", None)


def test_lote_grava_pagina_em_uma_transacao(raw):
    outra = {**raw, "uid": "11111111-1111-4111-8111-111111111111"}
    with patch.object(orders, "SessionLocal") as MockSession, patch.object(orders, "log_erro"):
        sess = _sessao_mock(MockSession)
        assert orders.upsert_orders([raw, outra, {}]) == (2, 1)    # {} sem uid = erro
    sess.execute.assert_called_once()                               # executemany
    assert len(sess.execute.call_args.args[1]) == 2
    sess.commit.assert_called_once()


def test_lote_falha_refaz_linha_a_linha_e_isola_o_ruim(raw):
    ruim = {**raw, "uid": "ruim"}

    def execute(_sql, params):
        if isinstance(params, list) or params["uid"] == "ruim":
            raise RuntimeError("violação")

    with patch.object(orders, "SessionLocal") as MockSession, \
         patch.object(orders, "_log_erro") as log_erro:
        _sessao_mock(MockSession).execute.side_effect = execute
        assert orders.upsert_orders([raw, ruim]) == (1, 1)
    assert log_erro.call_args.args[:2] == ("order_upsert_falhou", "ruim")


# --- leitura -----------------------------------------------------------------------
def test_listar_orders_parametriza_filtros():
    from datetime import date
    with patch.object(orders, "SessionLocal") as MockSession:
        sess = _sessao_mock(MockSession)
        sess.execute.return_value.scalar_one.return_value = 0
        sess.execute.return_value.mappings.return_value.all.return_value = []
        sess.execute.return_value.all.return_value = [("invoiced", 3)]
        r = orders.listar_orders(50, 0, status=["invoiced"], cycle=2026,
                                 search="50%_off", date_from=date(2026, 1, 1), date_to=date(2026, 1, 31))

    sql_count, params = sess.execute.call_args_list[0].args
    assert "status = ANY(:status)" in sql_count.text and "50%" not in sql_count.text   # valor não vai no SQL
    assert params["q"] == "%50\\%\\_off%"                                              # curingas escapados
    assert params["dt"] == date(2026, 2, 1)                                            # date_to inclusivo
    assert r["resumo"]["por_status"] == {"invoiced": 3}
