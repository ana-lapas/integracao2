"""Testes do orquestrador de orders (sem HTTP real, sem banco real)."""
import json
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from app.integrations.eskolare import order_sync
from app.integrations.eskolare.exceptions import EskolareAuthError

SLUG = "colegio-nossa-senhora-das-gracas-ms"


def _order(uid: str, date_updated: str) -> dict:
    return {"uid": uid, "date_updated": date_updated, "order_number": f"N-{uid}"}


# 2 páginas, 1 order cada, em ordem decrescente de date_updated (como a API devolve)
PAGINAS = [
    {"count": 2, "next": "http://x/?offset=1", "results": [_order("a", "2026-08-10T12:00:00-03:00")]},
    {"count": 2, "next": None, "results": [_order("b", "2026-08-09T12:00:00-03:00")]},
]


@pytest.fixture
def mocks():
    """Client com 2 páginas, upsert ok, sem checkpoint anterior, sleep mockado."""
    client = MagicMock()
    client.get.side_effect = [dict(p) for p in PAGINAS]
    with patch.object(order_sync, "EskolareClient") as Client, \
         patch.object(order_sync, "EskolareSettings") as Settings, \
         patch.object(order_sync, "upsert_orders", side_effect=lambda rows, **_: (len(rows), 0)) as upsert, \
         patch.object(order_sync, "_ler_checkpoint", return_value=None) as ler, \
         patch.object(order_sync, "_gravar_checkpoint") as gravar, \
         patch.object(order_sync, "religar_orfaos") as religar, \
         patch.object(order_sync.time, "sleep"):
        Client.return_value.__enter__.return_value = client
        Settings.return_value.institution_slug = SLUG
        Settings.return_value.env = "production"
        yield {"client": client, "upsert": upsert, "ler": ler, "gravar": gravar, "religar": religar}


def _eventos(stream) -> list[dict]:
    return [json.loads(chunk.removeprefix("data: ")) for chunk in stream]


def test_stream_emite_sequencia_completa(mocks):
    eventos = _eventos(order_sync.sync_orders_stream())

    assert [e["status"] for e in eventos] == ["starting", "started", "progress", "progress", "done"]
    assert eventos[1] == {"status": "started", "total_estimado": 2}
    assert eventos[2] == {"status": "progress", "page": 1, "total_so_far": 1,
                          "total_estimado": 2, "inseridos": 1, "erros": 0}
    assert eventos[-1]["total"] == 2 and eventos[-1]["inseridos"] == 2 and eventos[-1]["erros"] == 0
    assert "duracao_s" in eventos[-1]
    mocks["gravar"].assert_called_once()


def test_params_obrigatorios_da_api(mocks):
    order_sync.sync_orders()

    primeira = mocks["client"].get.call_args_list[0]
    assert primeira.args[0] == "orders/"                      # sem prefixo /api/integrations/...
    params = primeira.kwargs["params"]
    assert params["full_details"] == "true"
    assert params["ordering"] == "-date_updated"
    assert params["site"] == SLUG                             # slug do SELLER
    assert params["limit"] == 50 and params["offset"] == 0   # páginas de 50 (spec do cron, memória)
    assert mocks["client"].get.call_args_list[1].kwargs["params"]["offset"] == 1


def test_site_slug_padrao_repassado_ao_repo(mocks):
    order_sync.sync_orders()
    assert mocks["upsert"].call_args.kwargs["site_slug_padrao"] == SLUG


def test_checkpoint_gravado_com_horario_de_inicio(mocks):
    antes = datetime.now(timezone.utc)
    order_sync.sync_orders()
    inicio = mocks["gravar"].call_args.args[0]
    assert antes <= inicio <= datetime.now(timezone.utc)


def test_cursor_incremental_para_na_order_antiga(mocks):
    # checkpoint entre as duas orders: a da 1ª página é nova, a da 2ª já foi sincronizada
    mocks["ler"].return_value = datetime(2026, 8, 10, 0, 0, tzinfo=timezone.utc)
    stats = order_sync.sync_orders()

    assert stats["total"] == 1 and stats["inseridos"] == 1
    assert mocks["client"].get.call_count == 2              # leu a 2ª página e parou nela
    assert mocks["upsert"].call_args_list[1].args[0] == []  # nada novo na 2ª página
    mocks["gravar"].assert_called_once()


def test_cursor_considera_margem_de_relogio(mocks):
    # checkpoint 2 min DEPOIS da order "a": com margem de 5 min ela ainda é reprocessada
    a = datetime.fromisoformat("2026-08-10T12:00:00-03:00")
    mocks["ler"].return_value = a.astimezone(timezone.utc).replace(minute=2)
    stats = order_sync.sync_orders()
    assert stats["total"] == 1


def test_filtrar_pelo_cursor_sem_cursor_aceita_tudo():
    results = PAGINAS[0]["results"] + PAGINAS[1]["results"]
    assert order_sync._filtrar_pelo_cursor(results, None) == (results, False)


def test_order_sem_date_updated_e_tratada_como_nova():
    cursor = datetime(2030, 1, 1, tzinfo=timezone.utc)
    novas, atingido = order_sync._filtrar_pelo_cursor([{"uid": "x"}], cursor)
    assert [o["uid"] for o in novas] == ["x"] and atingido is False


def test_falha_fatal_emite_error_e_nao_avanca_checkpoint(mocks):
    mocks["client"].get.side_effect = EskolareAuthError("401 secret-token")
    eventos = _eventos(order_sync.sync_orders_stream())

    assert eventos[-1]["status"] == "error"
    assert "secret-token" not in eventos[-1]["message"]
    mocks["gravar"].assert_not_called()


def test_erros_da_pagina_somam_e_falha_inesperada_nao_aborta(mocks):
    mocks["upsert"].side_effect = [(0, 1), RuntimeError("boom")]
    stats = order_sync.sync_orders()

    assert stats["total"] == 2 and stats["inseridos"] == 0 and stats["erros"] == 2
    mocks["gravar"].assert_called_once()


def test_cada_pagina_religa_os_payments_daquelas_orders(mocks):
    order_sync.sync_orders()
    numeros = [n for chamada in mocks["religar"].call_args_list for n in chamada.args[0]]
    assert mocks["religar"].call_count == 2 and numeros and all(n.startswith("N-") for n in numeros)
