"""Testes do repositório de customers (sem HTTP, sem banco real)."""
from unittest.mock import patch, MagicMock
from app.integrations.eskolare import customers
from app.integrations.eskolare.utils import normalizar_phone, normalizar_cpf


def test_normalizar_phone():
    assert normalizar_phone("5511999990000") == "11999990000"
    assert normalizar_phone("+5511999990000") == "11999990000"
    assert normalizar_phone("(11) 99999-0000") == "11999990000"
    assert normalizar_phone("11999990000") == "11999990000"
    assert normalizar_phone(None) is None
    assert normalizar_phone("") is None
    assert normalizar_phone("123") is None  # inválido


def test_normalizar_cpf():
    assert normalizar_cpf("72156240728") == "72156240728"
    assert normalizar_cpf("721.562.407-28") == "72156240728"
    assert normalizar_cpf(None) is None
    assert normalizar_cpf("123") is None


def test_upsert_sem_uid_e_pulado():
    assert customers.upsert_customer({}) is False


def test_upsert_valido():
    raw = {
        "uid": "ddf2fe31-e0c7-4f7b-baae-ba46a18326d5",
        "email": "JANE@EXAMPLE.COM",
        "first_name": "Jane",
        "last_name": "Doe",
        "tax_document": "721.562.407-28",
        "phone_number": "+5511999990000",
        "site": {"uid": "34f1ddad-...", "subdomain": "skoolare"},
    }
    with patch("app.integrations.eskolare.customers.SessionLocal") as MockSession:
        mock_session = MagicMock()
        MockSession.return_value.__enter__.return_value = mock_session
        assert customers.upsert_customer(raw) is True
        mock_session.execute.assert_called_once()
        mock_session.commit.assert_called_once()

# --- upsert_customers (lote) ------------------------------------------------
def _sessao_mock(MockSession):
    sess = MagicMock()
    MockSession.return_value.__enter__.return_value = sess
    return sess


def test_lote_grava_pagina_em_uma_transacao():
    raws = [{"uid": "a"}, {"uid": "b"}, {}]          # {} = inválido (sem uid)
    with patch.object(customers, "SessionLocal") as MockSession, \
         patch.object(customers, "_log_erro") as log_erro:
        sess = _sessao_mock(MockSession)
        assert customers.upsert_customers(raws) == (2, 1)
    sess.execute.assert_called_once()
    assert [p["uid"] for p in sess.execute.call_args.args[1]] == ["a", "b"]
    sess.commit.assert_called_once()
    log_erro.assert_called_once()


def test_lote_falha_refaz_linha_a_linha_e_isola_o_ruim():
    def execute(_sql, params):
        if isinstance(params, list) or params["uid"] == "ruim":
            raise RuntimeError("violação")
    with patch.object(customers, "SessionLocal") as MockSession, \
         patch.object(customers, "_log_erro") as log_erro:
        _sessao_mock(MockSession).execute.side_effect = execute
        assert customers.upsert_customers([{"uid": "a"}, {"uid": "ruim"}, {"uid": "c"}]) == (2, 1)
    assert log_erro.call_args.args[:2] == ("customer_upsert_falhou", "ruim")
