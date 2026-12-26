"""Payload tolerante (campo novo/ausente, document vazio, installment nulo) e memória com 6.000 transações."""
import tracemalloc
from unittest.mock import MagicMock, patch

from app.cron import conciliacao as cron
from app.integrations.eskolare import customers, payments, transactions
from app.services.baixas import fila

TX = {"uid": "t1", "date_updated": "2026-12-01T10:00:00Z", "event": "sale", "type": "credit", "status": "withdrawn",
      "amount": "100.00", "installment": 2,
      "batch": {"uid": "b1", "batch_number": "SPL-1", "payment": {"uid": "p1", "code": "ORD-1-001", "order": {"order_number": "ORD-1"}}}}


def test_transacao_tolerante():
    assert transactions.montar_params(TX | {"campo_novo": {"x": 1}})["installment"] == 2   # campo novo: ignorado
    assert transactions.montar_params(TX | {"installment": None})["installment"] is None   # installment nulo
    minima = {"uid": "t2", "date_updated": "2026-12-01T10:00:00Z"}                        # quase tudo ausente
    p = transactions.montar_params(minima)
    assert p["batch_uid"] is None and p["installment"] is None and p["withdrawal_code"] is None
    with patch.object(transactions, "_log_erro"):
        assert transactions.montar_params({"event": "sale"}) is None                       # sem uid: descartada


def test_pagamento_tolerante():
    p = payments.montar_params({"uid": "p1", "label": "", "code": "", "campo_novo": 1, "total": "10.00"})
    assert p["label"] is None and p["code"] is None and p["installments"] is None and str(p["amount"]) == "10.00"
    assert "campo_novo" not in p and "funding_instrument" not in p


def test_cliente_com_documento_vazio():
    p = customers.montar_params({"uid": "c1", "full_name": "Fulana", "tax_document": "", "campo_novo": True})
    assert p is not None and p["tax_document"] is None


def _pagina(n: int, i: int, ultima: bool) -> dict:
    """Página da API com 100 transações realistas (cerca de 1 KB cada)."""
    return {"count": n, "next": None if ultima else f"https://api.example/transactions/?page={i + 2}", "results": [
        {**TX, "uid": f"t{i}-{k}", "description": "x" * 300, "installment": k % 12 + 1,
         "batch": {**TX["batch"], "uid": f"b{i}-{k % 10}", "batch_number": f"SPL-{i}-{k % 10}"}}
        for k in range(100)]}


def test_6000_transacoes_ficam_abaixo_de_256_mb(conexao):
    """O _sync_eventos REAL das transações, página a página, com a API e a gravação simuladas."""
    contador = iter(range(60))   # cada página é criada quando pedida, DENTRO da medição (como a API entrega)
    cliente = MagicMock()
    cliente.__enter__.return_value.get.side_effect = lambda *_a, **_k: (lambda i: _pagina(6000, i, i == 59))(next(contador))
    etapa = next(e for e in cron.ETAPAS if e.nome == "sync_transactions")
    with patch.object(fila, "schema_pronto", return_value=True), patch.object(fila, "reavaliar", return_value={}), \
         patch.object(transactions, "EskolareClient", return_value=cliente), \
         patch.object(transactions, "EskolareSettings"), \
         patch.object(transactions, "compute_watermark", return_value=cron.date(2026, 1, 1)), \
         patch.object(transactions, "_gravar_watermark"), \
         patch.object(transactions, "_gravar_pagina", side_effect=lambda v: (len(v), 0, 10)):
        assert cron.executar(etapas=(etapa,)) == 0
    passo = conexao.steps[0]
    assert passo["status"] == "OK" and passo["counts"]["total"] == 6000 and passo["counts"]["inseridos"] == 6000
    assert conexao.final["m"] < 256 and passo["peak_memory_mb"] < 256
    assert not tracemalloc.is_tracing()   # o cron desliga o tracemalloc no fim
