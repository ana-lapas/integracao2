"""Testes do orquestrador de payments (sem HTTP real, sem banco real).

Usa o payment ORD-55QW8FG-001 (fixture) + um segundo payment de outra order
para cobrir os dois casos de vínculo: order encontrada e não encontrada.
"""
import json
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.integrations.eskolare import payment_sync
from app.integrations.eskolare.exceptions import EskolareAuthError

SLUG = "colegio-nossa-senhora-das-gracas-ms"
FIXTURE = Path(__file__).parent / "fixtures" / "payment_ORD-55QW8FG-001.json"
ORDER_UID = "7f1547d2-d57c-4cc1-a380-fdd01c74cd8e"

REAL = json.loads(FIXTURE.read_text(encoding="utf-8"))              # date_updated 2026-08-10 11:47 -03
ANTIGO = {**REAL, "uid": "22222222-2222-4222-8222-222222222222", "code": "ORD-ANTIGO-001",
          "order_number": "111111111111-01", "date_updated": "2026-08-09T12:00:00-03:00"}

# 2 páginas, 1 payment cada, em ordem decrescente de date_updated (como a API devolve)
PAGINAS = [
    {"count": 2, "next": "http://x/?offset=1", "results": [REAL]},
    {"count": 2, "next": None, "results": [ANTIGO]},
]


@pytest.fixture
def mocks():
    """Client com 2 páginas; só a order do REAL existe no banco; sem checkpoint anterior."""
    client = MagicMock()
    client.get.side_effect = [json.loads(json.dumps(p)) for p in PAGINAS]
    conhecidas = {REAL["order_number"]: ORDER_UID}
    with patch.object(payment_sync, "EskolareClient") as Client, \
         patch.object(payment_sync, "EskolareSettings") as Settings, \
         patch.object(payment_sync, "upsert_payments", side_effect=lambda rows, *_: (len(rows), 0)) as upsert, \
         patch.object(payment_sync, "_buscar_order_uids",
                      side_effect=lambda nums: {n: conhecidas[n] for n in nums if n in conhecidas}) as buscar, \
         patch.object(payment_sync, "log_erro") as log_erro, \
         patch.object(payment_sync, "_ler_checkpoint", return_value=None) as ler, \
         patch.object(payment_sync, "_gravar_checkpoint") as gravar, \
         patch.object(payment_sync, "religar_orfaos") as religar, \
         patch.object(payment_sync.time, "sleep"):
        Client.return_value.__enter__.return_value = client
        Settings.return_value.institution_slug = SLUG
        Settings.return_value.env = "production"
        yield {"client": client, "upsert": upsert, "buscar": buscar, "log_erro": log_erro,
               "ler": ler, "gravar": gravar, "religar": religar}


def _eventos(stream) -> list[dict]:
    return [json.loads(chunk.removeprefix("data: ")) for chunk in stream]


def test_stream_emite_sequencia_completa(mocks):
    eventos = _eventos(payment_sync.sync_payments_stream())

    assert [e["status"] for e in eventos] == ["starting", "started", "progress", "progress", "done"]
    assert eventos[1] == {"status": "started", "total_estimado": 2}
    assert eventos[2] == {"status": "progress", "page": 1, "total_so_far": 1,
                          "total_estimado": 2, "inseridos": 1, "erros": 0}
    final = eventos[-1]
    assert (final["total"], final["inseridos"], final["erros"], final["sem_order"]) == (2, 2, 0, 1)
    assert "duracao_s" in final
    mocks["gravar"].assert_called_once()


def test_params_da_api_sem_full_details(mocks):
    payment_sync.sync_payments()

    primeira = mocks["client"].get.call_args_list[0]
    assert primeira.args[0] == "payments/"                     # sem prefixo /api/integrations/...
    params = primeira.kwargs["params"]
    assert "full_details" not in params
    assert params["ordering"] == "-date_updated"
    assert params["site"] == SLUG                              # slug do SELLER
    assert params["limit"] == 50 and params["offset"] == 0   # páginas de 50 (spec do cron, memória)
    assert mocks["client"].get.call_args_list[1].kwargs["params"]["offset"] == 1


def test_order_uid_ligado_via_order_number_em_lote(mocks):
    payment_sync.sync_payments()

    # 1 lookup por página, com os order_numbers da página
    assert [c.args[0] for c in mocks["buscar"].call_args_list] == [["968638755991-01"], ["111111111111-01"]]
    rows, order_uids = mocks["upsert"].call_args_list[0].args
    assert rows[0]["code"] == "ORD-55QW8FG-001"
    assert order_uids == {"968638755991-01": ORDER_UID}


def test_order_inexistente_vira_none_e_e_logada_sem_dados_de_cartao(mocks):
    stats = payment_sync.sync_payments()

    assert stats["sem_order"] == 1 and stats["inseridos"] == 2   # gravado mesmo sem order
    assert mocks["upsert"].call_args_list[1].args[1] == {}        # repo recebe sem vínculo → order_uid None
    mocks["log_erro"].assert_called_once()
    servico, entidade, uid, payload = mocks["log_erro"].call_args.args
    assert (servico, entidade, uid) == ("payment_order_nao_encontrado", "payment", ANTIGO["uid"])
    assert "funding_instrument" not in payload and "customer_ip_address" not in payload


def test_buscar_order_uids_faz_uma_query_com_any():
    with patch.object(payment_sync, "SessionLocal") as MockSession:
        sess = MockSession.return_value.__enter__.return_value
        sess.execute.return_value.all.return_value = [("968638755991-01", ORDER_UID)]
        r = payment_sync._buscar_order_uids(["968638755991-01", None, "968638755991-01", "x"])

    sess.execute.assert_called_once()
    sql, params = sess.execute.call_args.args
    assert "order_number = ANY(:order_numbers)" in sql.text
    assert params == {"order_numbers": ["968638755991-01", "x"]}  # sem None, sem repetição
    assert r == {"968638755991-01": ORDER_UID}


def test_buscar_order_uids_sem_numeros_nao_vai_ao_banco():
    with patch.object(payment_sync, "SessionLocal") as MockSession:
        assert payment_sync._buscar_order_uids([None, ""]) == {}
    MockSession.assert_not_called()


def test_checkpoint_gravado_com_horario_de_inicio(mocks):
    antes = datetime.now(timezone.utc)
    payment_sync.sync_payments()
    inicio = mocks["gravar"].call_args.args[0]
    assert antes <= inicio <= datetime.now(timezone.utc)


def test_cursor_incremental_para_no_payment_antigo(mocks):
    # checkpoint entre os dois payments: o da 1ª página é novo, o da 2ª já foi sincronizado
    mocks["ler"].return_value = datetime(2026, 8, 10, 0, 0, tzinfo=timezone.utc)
    stats = payment_sync.sync_payments()

    assert stats["total"] == 1 and stats["inseridos"] == 1 and stats["sem_order"] == 0
    assert mocks["client"].get.call_count == 2               # leu a 2ª página e parou nela
    assert mocks["upsert"].call_args_list[1].args[0] == []   # nada novo na 2ª página
    mocks["gravar"].assert_called_once()


def test_falha_fatal_emite_error_e_nao_avanca_checkpoint(mocks):
    mocks["client"].get.side_effect = EskolareAuthError("401 secret-token")
    eventos = _eventos(payment_sync.sync_payments_stream())

    assert eventos[-1]["status"] == "error"
    assert "secret-token" not in eventos[-1]["message"]
    mocks["gravar"].assert_not_called()


def test_falha_inesperada_na_pagina_nao_aborta(mocks):
    mocks["upsert"].side_effect = [(0, 1), RuntimeError("boom")]
    stats = payment_sync.sync_payments()

    assert stats["total"] == 2 and stats["inseridos"] == 0 and stats["erros"] == 2
    mocks["gravar"].assert_called_once()


def test_religa_orfaos_no_fim_do_sync(mocks):
    """Payment gravado antes da order fica órfão; o fim do sync liga os que já têm order."""
    payment_sync.sync_payments()
    mocks["religar"].assert_called_once_with()


def test_religar_orfaos_so_toca_order_uid_nulo():
    from app.integrations.eskolare import payments
    with patch.object(payments, "SessionLocal") as sessao:
        s = sessao.return_value.__enter__.return_value
        s.execute.return_value.rowcount = 2
        assert payments.religar_orfaos(["N1", "N2"]) == 2
        sql, params = str(s.execute.call_args.args[0]), s.execute.call_args.args[1]
        assert "p.order_uid IS NULL" in sql and "ANY(:nums)" in sql and params == {"nums": ["N1", "N2"]}
        assert "ANY" not in str(payments.religar_orfaos() or s.execute.call_args.args[0])
        s.execute.reset_mock()
        assert payments.religar_orfaos([]) == 0
        s.execute.assert_not_called()
