"""Testes do orquestrador de customers (sem HTTP real, sem banco real)."""
import json
from unittest.mock import MagicMock, patch

import pytest

from app.integrations.eskolare import customer_sync
from app.integrations.eskolare.exceptions import EskolareAuthError

PAGINAS = [
    {"count": 3, "next": "http://x/?offset=2", "results": [{"uid": "a"}, {"uid": "b"}]},
    {"count": 3, "next": None, "results": [{"uid": "c"}]},
]


@pytest.fixture
def mocks():
    """Client com 2 páginas, upsert ok, checkpoint e sleep mockados."""
    client = MagicMock()
    client.get.side_effect = PAGINAS
    with patch.object(customer_sync, "EskolareClient") as Client, \
         patch.object(customer_sync, "EskolareSettings"), \
         patch.object(customer_sync, "upsert_customers",
                      side_effect=lambda rows: (len(rows), 0)) as upsert, \
         patch.object(customer_sync, "_atualizar_checkpoint") as checkpoint, \
         patch.object(customer_sync.time, "sleep"):
        Client.return_value.__enter__.return_value = client
        yield {"client": client, "upsert": upsert, "checkpoint": checkpoint}


def _eventos(stream) -> list[dict]:
    return [json.loads(chunk.removeprefix("data: ")) for chunk in stream]


def test_stream_emite_sequencia_completa(mocks):
    eventos = _eventos(customer_sync.sync_customers_stream())

    assert [e["status"] for e in eventos] == ["starting", "started", "progress", "progress", "done"]
    assert eventos[1]["total_estimado"] == 3
    assert eventos[2] == {"status": "progress", "page": 1, "total_so_far": 2,
                          "total_estimado": 3, "inseridos": 2, "erros": 0}
    assert eventos[-1]["total"] == 3 and eventos[-1]["inseridos"] == 3
    assert "duracao_s" in eventos[-1]
    mocks["checkpoint"].assert_called_once()


def test_erros_da_pagina_somam_e_falha_inesperada_nao_aborta(mocks):
    # página 1: repo reporta 1 ok + 1 erro; página 2: exceção inesperada
    mocks["upsert"].side_effect = [(1, 1), RuntimeError("boom")]
    stats = customer_sync.sync_customers()

    assert stats["total"] == 3 and stats["inseridos"] == 1 and stats["erros"] == 2
    assert "status" not in stats
    mocks["checkpoint"].assert_called_once()


def test_falha_fatal_emite_error_e_nao_avanca_checkpoint(mocks):
    mocks["client"].get.side_effect = EskolareAuthError("401 secret-token")
    eventos = _eventos(customer_sync.sync_customers_stream())

    assert eventos[-1]["status"] == "error"
    assert "secret-token" not in eventos[-1]["message"]
    mocks["checkpoint"].assert_not_called()


def test_respeita_max_pages(mocks):
    mocks["client"].get.side_effect = [{**PAGINAS[0]}] * 5
    with patch.object(customer_sync, "MAX_PAGES", 2):
        stats = customer_sync.sync_customers()
    assert stats["total"] == 4
    assert mocks["client"].get.call_count == 2
