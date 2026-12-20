"""Sync de transações: página atômica, banco desatualizado e mensagens de erro seguras."""
from unittest.mock import MagicMock, patch

import pytest
from psycopg.errors import UndefinedColumn
from sqlalchemy.exc import ProgrammingError

from app.core.logging import rid_atual
from app.integrations.eskolare import transactions as tx
from app.integrations.eskolare.customer_sync import mensagem_erro
from app.services.baixas import fila

LINHA = {"uid": "t1", "batch_uid": "b1", "installment": 1}


def _sessao(falha_no_recalculo: bool):
    s = MagicMock()
    s.__enter__.return_value = s
    s.execute.side_effect = [None, RuntimeError("recálculo")] if falha_no_recalculo else None
    return s


def test_pagina_grava_transacoes_e_parcelas_num_commit_so():
    s = _sessao(False)
    with patch.object(tx, "SessionLocal", return_value=s), \
         patch.object(tx, "recalcular_batches", return_value=1) as recalc, \
         patch.object(tx, "gravar_lote") as linha_a_linha:
        assert tx._gravar_pagina([LINHA]) == (1, 0, 1)
    recalc.assert_called_once_with({("b1", 1)}, s)   # mesma sessão → mesma transação
    s.commit.assert_called_once()
    linha_a_linha.assert_not_called()


def test_pagina_com_erro_nao_comita_nada_e_refaz_linha_a_linha():
    s = _sessao(True)
    with patch.object(tx, "SessionLocal", return_value=s), \
         patch.object(tx, "gravar_lote", return_value=(1, 0)) as linha_a_linha, \
         patch.object(tx, "_UPSERT_BATCH"):
        # 1ª chamada (página) falha no recálculo; o fallback recalcula numa sessão própria
        with patch.object(tx, "recalcular_batches", side_effect=[RuntimeError("x"), 1]):
            assert tx._gravar_pagina([LINHA]) == (1, 0, 1)
    s.commit.assert_not_called()   # o "with" fecha a sessão sem commit → rollback
    linha_a_linha.assert_called_once()


def test_sync_para_antes_da_eskolare_se_o_banco_estiver_desatualizado():
    with patch.object(fila, "schema_pronto", return_value=False), patch.object(tx, "EskolareClient") as cliente:
        eventos = list(tx.sync_transactions_stream())
    cliente.assert_not_called()
    assert len(eventos) == 1 and '"error"' in eventos[0] and fila.MIGRACAO in eventos[0]


def test_mensagem_de_coluna_inexistente_aponta_a_migracao_sem_sql():
    orig = MagicMock(spec=UndefinedColumn)
    orig.diag.message_primary = 'column "batch_number" does not exist'
    exc = ProgrammingError("INSERT INTO x VALUES (:segredo)", {}, orig)
    msg = mensagem_erro(exc)
    assert msg.startswith('Banco desatualizado (column "batch_number" does not exist)')
    assert "INSERT" not in msg and "segredo" not in msg


@pytest.mark.parametrize("rid,fim", [("abc123", "Código para o suporte: rid=abc123"), (None, "Consulte os logs do servidor.")])
def test_mensagem_generica_tem_tipo_e_rid_mas_nao_o_texto(rid, fim):
    token = rid_atual.set(rid)
    try:
        msg = mensagem_erro(KeyError("cpf 123.456.789-00"))
    finally:
        rid_atual.reset(token)
    assert msg == f"Erro interno no sync (KeyError). {fim}"
