"""Worker da fila de baixas: idempotência, crash, 4xx/5xx e mudança de estado (RN-02, RN-10, RN-15)."""
from datetime import datetime, timezone
from decimal import Decimal as D
from unittest.mock import patch

import httpx
import pytest

from app.services.conta_azul.auth import ContaAzulAuthError
from app.services.conta_azul.receitas import ContaAzulApiError, ResultadoIncertoError
from . import worker as W

PARCELAS = [{"payment_uid": "pay", "numero": 1, "parcela_id": "par-1", "valor": "100.00"}]
BATCH = {"id": 7, "batch_status": "WITHDRAWN", "tem_chargeback": False, "conta_azul_baixa_id": None,
         "status_envio": "PENDENTE_ENVIO", "payment_uid_txt": "pay", "installment": 1, "batch_number": "SPL-1",
         "commission_amount": D("4.50"), "anticipation_amount": D("0"), "gross_amount": D("100"), "net_amount": D("95.5"),
         "data_saque": datetime(2026, 12, 1, 13, tzinfo=timezone.utc), "data_liquidacao": None,
         "conta_azul_parcelas": PARCELAS}
JOB = {"id": 1, "batch_id": 7, "tentativas": 1}


@pytest.fixture
def ca():
    with patch.object(W, "_carregar", return_value=dict(BATCH)) as carregar, \
         patch.object(W.ca_baixas, "baixa_existente", return_value=None) as existente, \
         patch.object(W.ca_baixas, "criar_baixa", return_value="baixa-9") as criar, \
         patch.object(W, "_concluir") as concluir, patch.object(W, "_reagendar") as reagendar:
        yield {"carregar": carregar, "existente": existente, "criar": criar, "concluir": concluir, "reagendar": reagendar}


def test_sacado_vira_baixa_com_bruto_e_taxa(ca):
    assert W.processar_job(JOB, "development", "cf") == "feita"
    parcela, payload = ca["criar"].call_args.args
    assert parcela == "par-1" and payload["composicao_valor"]["valor_bruto"] == 100.0
    assert payload["composicao_valor"]["taxa"] == 4.5 and payload["data_pagamento"] == "2026-12-01"
    ca["concluir"].assert_called_once_with(1, 7, "baixa-9", "ENVIADO", None, "development")


def test_crash_depois_do_200_reconcilia_pelo_get_sem_novo_post(ca):
    """A baixa foi criada mas o id não foi salvo: a próxima tentativa só grava o id."""
    ca["existente"].return_value = "baixa-ja-feita"
    assert W.processar_job(JOB, "development", "cf") == "ja_existia"
    ca["criar"].assert_not_called()
    assert ca["concluir"].call_args.args[2] == "baixa-ja-feita"


@pytest.mark.parametrize("mudanca", [{"tem_chargeback": True}, {"batch_status": "REVERTED"}, {"conta_azul_baixa_id": "b"}])
def test_estado_mudou_desde_a_fila(ca, mudanca):
    ca["carregar"].return_value = {**BATCH, **mudanca}
    assert W.processar_job(JOB, "development", "cf") == "ignorado"
    ca["existente"].assert_not_called() and ca["criar"].assert_not_called()


@pytest.mark.parametrize("erro,definitivo", [
    (ContaAzulApiError(400, "x", "s"), True), (ContaAzulApiError(422, "x", "s"), True),
    (ContaAzulApiError(429, "x", "s"), False), (ContaAzulApiError(502, "x", "s"), False),
    (ResultadoIncertoError("x"), False), (httpx.ReadTimeout("x"), False),
])
def test_4xx_falha_e_5xx_reagenda(ca, erro, definitivo):
    ca["criar"].side_effect = erro
    W.processar_job(JOB, "development", "cf")
    assert ca["reagendar"].call_args.args[2] is definitivo


def test_sem_conexao_nao_gasta_tentativa(ca):
    ca["existente"].side_effect = ContaAzulAuthError("x")
    assert W.processar_job(JOB, "development", "cf") == "reagendado"
    assert ca["reagendar"].call_args.kwargs == {"definitivo": False, "contar": False}


def test_inconsistencia_vai_para_verificar(ca):
    ca["carregar"].return_value = {**BATCH, "installment": 3}
    assert W.processar_job(JOB, "development", "cf") == "falhou"
    assert ca["concluir"].call_args.args[3] == "VERIFICAR_MANUAL"
    ca["criar"].assert_not_called()


def test_esperas_entre_tentativas():
    assert [W.espera(n) for n in range(1, 9)] == [60, 300, 1800, 7200, 21600, 21600, 21600, 21600]


def test_reagendar_falha_de_vez_na_oitava():
    with patch.object(W, "SessionLocal") as sl:
        W._reagendar({"id": 1, "batch_id": 7, "tentativas": 8}, "502", definitivo=False)
        W._reagendar({"id": 1, "batch_id": 7, "tentativas": 3}, "502", definitivo=False)
    chamadas = [c.args[1] for c in sl.return_value.__enter__.return_value.execute.call_args_list if "outbox_jobs" in str(c.args[0])]
    assert [c["st"] for c in chamadas] == ["FAILED", "PENDING"]


def test_dry_run_nao_processa():
    with patch.object(W, "get_settings") as gs, patch.object(W, "_clamar") as clamar:
        gs.return_value.dry_run = True
        assert W.processar_fila() == {"dry_run": True}
    clamar.assert_not_called()


# --- processar_job_id (botão da conciliação, RN-16) ----------------------------------------------
@pytest.fixture
def um_job():
    from unittest.mock import MagicMock
    s = MagicMock(env="development", dry_run=False)
    with patch.object(W, "get_settings", return_value=s), \
         patch.object(W, "obter_configuracao_atual", return_value={"conta_financeira": "cf"}), \
         patch.object(W, "SessionLocal") as sessao, patch.object(W, "processar_job", return_value="ENVIADO") as proc, \
         patch.object(W.conciliacao_eskolare, "limpar_cache") as limpar:
        claim = sessao.return_value.__enter__.return_value.execute.return_value.mappings.return_value.first
        yield {"settings": s, "claim": claim, "processar": proc, "limpar": limpar}


def test_processar_job_id_usa_o_mesmo_processar_job(um_job):
    um_job["claim"].return_value = dict(JOB)
    assert W.processar_job_id(1) == "ENVIADO"
    um_job["processar"].assert_called_once_with(JOB, "development", "cf")
    um_job["limpar"].assert_called_once()


def test_processar_job_id_job_ja_pego_ou_dry_run_nao_faz_nada(um_job):
    um_job["claim"].return_value = None            # outro processo pegou (SKIP LOCKED) ou já não está PENDING
    assert W.processar_job_id(1) is None
    um_job["settings"].dry_run = True
    assert W.processar_job_id(1) is None
    um_job["processar"].assert_not_called()
