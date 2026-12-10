"""Testes do repositório de payments (sem HTTP, sem banco real).

Fixture: payment REAL ORD-55QW8FG-001 (List Payments), da order 968638755991-01.
Só `funding_instrument` e `customer_ip_address` são fictícios — estão lá para
provar que são descartados.
"""
import json
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.integrations.eskolare import payments

FIXTURE = Path(__file__).parent / "fixtures" / "payment_ORD-55QW8FG-001.json"
ORDER_UID = "7f1547d2-d57c-4cc1-a380-fdd01c74cd8e"     # eskolare_uid da order 968638755991-01


@pytest.fixture
def raw() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _sessao_mock(MockSession) -> MagicMock:
    sess = MagicMock()
    MockSession.return_value.__enter__.return_value = sess
    return sess


# --- mapper ------------------------------------------------------------------------
def test_mapper_valores_reais(raw):
    p = payments.montar_params(raw, ORDER_UID)

    assert p["code"] == "ORD-55QW8FG-001"
    assert p["amount"] == Decimal("94.80")                  # amount = total
    assert p["installments"] == 3
    assert p["installment_amount"] == Decimal("31.60")
    assert p["captured_amount"] == Decimal("94.80") and p["refunded_amount"] == Decimal("0.00")
    assert p["interest_rate"] == Decimal("0.000000")
    assert p["monthly_interest_rate"] is None and p["late_payment_fine"] is None
    assert p["date_paid"] == raw["auth_date"]               # date_paid = auth_date
    assert p["status"] == "authorized" and p["charge_status"] == "fully-charged"
    assert p["label"] is None                                # "" → None


def test_order_uid_linkado_via_order_number(raw):
    p = payments.montar_params(raw, ORDER_UID)
    assert p["order_number"] == "968638755991-01"
    assert p["order_uid"] == ORDER_UID


def test_payment_method_salvo_em_jsonb_sem_extras(raw):
    metodo = json.loads(payments.montar_params(raw)["payment_method"])
    assert metodo["name"] == "Mastercard" and metodo["group"] == "credit_card"
    assert set(metodo) <= {"code", "name", "group", "brand"}


def test_funding_instrument_e_ip_nao_entram_no_insert(raw):
    p = payments.montar_params(raw, ORDER_UID)
    sql = payments._UPSERT_SQL.text

    assert "funding_instrument" not in sql and "customer_ip_address" not in sql
    assert not any("funding" in k or "ip_address" in k for k in p)
    serializado = json.dumps(p, default=str)
    # dígitos "000000" não entram na lista: colidiriam com interest_rate "0.000000"
    for sensivel in ("TITULAR FICTICIO", "203.0.113.10", "holder", "first_digits", "last_digits", "exp_year"):
        assert sensivel not in serializado


def test_upsert_nao_sobrescreve_estado_do_conta_azul():
    sql = payments._UPSERT_SQL.text
    for col in ("conta_azul_baixa_id", "status_envio", "tentativas_envio", "mensagem_erro"):
        assert col not in sql
    assert "ON CONFLICT (eskolare_uid) DO UPDATE" in sql
    # vínculo nunca é apagado se a order não for achada num re-sync
    assert "COALESCE(EXCLUDED.order_uid, eskolare_payments.order_uid)" in sql


# --- escrita -----------------------------------------------------------------------
def test_upsert_payment_valido(raw):
    with patch.object(payments, "SessionLocal") as MockSession:
        sess = _sessao_mock(MockSession)
        assert payments.upsert_payment(raw, ORDER_UID) is True
    params = sess.execute.call_args.args[1]
    assert "funding_instrument" not in params
    assert params["order_uid"] == ORDER_UID
    sess.commit.assert_called_once()


def test_upsert_payment_sem_uid_e_pulado_e_logado_sem_dados_de_cartao(raw):
    raw.pop("uid")
    with patch.object(payments, "log_erro") as log_erro:
        assert payments.upsert_payment(raw) is False
    servico, entidade, uid, payload = log_erro.call_args.args[:4]
    assert (servico, entidade, uid) == ("payment_sem_uid", "payment", None)
    assert "funding_instrument" not in payload and "customer_ip_address" not in payload


def test_lote_liga_order_uid_e_deixa_none_quando_order_nao_existe(raw):
    sem_order = {**raw, "uid": "11111111-1111-4111-8111-111111111111",
                 "code": "ORD-XXXX-001", "order_number": "000000000000-01"}
    with patch.object(payments, "SessionLocal") as MockSession:
        sess = _sessao_mock(MockSession)
        assert payments.upsert_payments([raw, sem_order], {"968638755991-01": ORDER_UID}) == (2, 0)
    sess.execute.assert_called_once()                       # 1 executemany p/ a página
    lote = sess.execute.call_args.args[1]
    assert [p["order_uid"] for p in lote] == [ORDER_UID, None]
    sess.commit.assert_called_once()


def test_lote_falha_refaz_linha_a_linha_e_isola_o_ruim(raw):
    ruim = {**raw, "uid": "ruim"}

    def execute(_sql, params):
        if isinstance(params, list) or params["uid"] == "ruim":
            raise RuntimeError("violação")

    with patch.object(payments, "SessionLocal") as MockSession, \
         patch.object(payments, "_log_erro") as log_erro:
        _sessao_mock(MockSession).execute.side_effect = execute
        assert payments.upsert_payments([raw, ruim]) == (1, 1)
    assert log_erro.call_args.args[:2] == ("payment_upsert_falhou", "ruim")


# --- leitura -----------------------------------------------------------------------
def test_listar_payments_parametriza_filtros():
    from datetime import date
    with patch.object(payments, "SessionLocal") as MockSession:
        sess = _sessao_mock(MockSession)
        sess.execute.return_value.scalar_one.return_value = 0
        sess.execute.return_value.mappings.return_value.all.return_value = []
        sess.execute.return_value.all.return_value = [("authorized", 548)]
        r = payments.listar_payments(50, 0, status=["authorized"], order_number=" 968638755991-01 ",
                                     search="ORD_55%", date_from=date(2026, 8, 1), date_to=date(2026, 8, 31))

    sql_count, params = sess.execute.call_args_list[0].args
    assert "status = ANY(:status)" in sql_count.text and "ORD_55" not in sql_count.text
    assert params["order_number"] == "968638755991-01"
    assert params["q"] == "%ORD\\_55\\%%"
    assert params["dt"] == date(2026, 9, 1)                  # date_to inclusivo
    assert "date_paid" in sql_count.text
    assert r["resumo"]["por_status"] == {"authorized": 548}
    assert "status_envio IS DISTINCT FROM 'IGNORADO'" in sql_count.text      # ocultos por padrão


def test_listar_payments_so_ignorados():
    with patch.object(payments, "SessionLocal") as MockSession:
        sess = _sessao_mock(MockSession)
        sess.execute.return_value.all.return_value = []
        payments.listar_payments(50, 0, ignorados=True)
    assert "status_envio IS NOT DISTINCT FROM 'IGNORADO'" in sess.execute.call_args_list[0].args[0].text
