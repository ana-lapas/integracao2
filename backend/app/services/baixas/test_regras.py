"""Regras puras da baixa (RN-02, RN-14, RN-15)."""
from datetime import date, datetime, timezone
from decimal import Decimal as D

import pytest

from app.integrations.eskolare.transactions import montar_params
from app.services.conta_azul.receitas import data_local
from . import fixtures as F
from . import regras as R


def _agregado(raws):
    return R.agregar([{**montar_params(t), "date": datetime.fromisoformat(t["date"]),
                       "withdrawal_date": datetime.fromisoformat(t["withdrawal"]["date_completed"]) if t["withdrawal"] else None}
                      for t in raws])


@pytest.mark.parametrize("statuses,esperado", [
    (["reverted", "withdrawn", "completed"], "REVERTED"), (["withdrawn", "completed", "available"], "WITHDRAWN"),
    (["completed", "available"], "COMPLETED"), (["available", "pending"], "AVAILABLE"), (["pending"], "PENDING"),
    ([], "PENDING"), (["WITHDRAWN"], "WITHDRAWN"), (["algo-novo"], "PENDING"),
])
def test_precedencia_do_status(statuses, esperado):
    assert R.compute_batch_status(statuses) == esperado


def test_liquido_tira_comissao_e_antecipacao_mas_nao_comissao_a_receber():
    assert R.compute_net_amount(D("6896.05"), D("551.29")) == D("6344.76")               # exemplo da spec
    assert R.compute_net_amount(D("100"), D("4.50"), D("2.00")) == D("93.50")
    assert _agregado(F.SPL_64XVVSK).net == D("95.50")                                     # receivable (1,00) fora


@pytest.mark.parametrize("raws,status,enfileira", [
    (F.SPL_3GL99TQ, "REVERTED", False), (F.SPL_64XVVSK, "PENDING", False), (F.SPL_5F68SE5, "REVERTED", False),
    (F.DISPONIVEL, "AVAILABLE", False), (F.SACADO, "WITHDRAWN", True),
])
def test_cenarios_da_spec(raws, status, enfileira):
    p = _agregado(raws)
    pay = raws[0]["batch"]["payment"]["uid"]
    inst = raws[0]["installment"]
    parcelas = [{"payment_uid": pay, "numero": inst, "parcela_id": "par-1", "valor": "6896.05"}]
    d = R.evaluate_transition(p, baixa_id=None, status_atual="PENDENTE_ENVIO", payment_status="authorized",
                              payment_envio="PENDENTE_ENVIO", parcelas_ca=parcelas, payment_uid=pay, installment=inst)
    assert p.batch_status == status and d.enfileirar is enfileira
    if status == "REVERTED":
        assert d.status_envio == "IGNORADO"


def test_cleared_nunca_decide():
    raws = [{**t, "cleared": True} for t in F.DISPONIVEL] + [{**t, "cleared": False} for t in []]
    assert _agregado(raws).batch_status == "AVAILABLE"
    assert not R.should_create_baixa("AVAILABLE", False, None)


def test_data_do_saque_e_nunca_a_de_autorizacao():
    p = _agregado(F.SACADO)
    assert p.data_saque and R.data_pagamento(p.data_saque, p.data_liquidacao, data_local) == date(2026, 12, 1)
    assert R.data_pagamento(None, datetime(2026, 11, 22, 13, tzinfo=timezone.utc), data_local) == date(2026, 11, 22)
    with pytest.raises(R.InconsistencyError):
        R.data_pagamento(None, None, data_local)


def test_parcela_certa_mesmo_com_dois_pagamentos():
    parcelas = [{"payment_uid": "a", "numero": 1, "parcela_id": "a1"}, {"payment_uid": "b", "numero": 1, "parcela_id": "b1"},
                {"payment_uid": "b", "numero": 2, "parcela_id": "b2"}]
    assert R.resolve_parcela_id(parcelas, "b", 1) == "b1" and R.resolve_parcela_id(parcelas, "b", 2) == "b2"
    for inst in (None, 0, 3):
        with pytest.raises(R.InconsistencyError):
            R.resolve_parcela_id(parcelas, "b", inst)
    assert R.valor_da_parcela([{"parcela_id": "x", "valor": "33.34"}], "x") == D("33.34")


def _decidir(baixa_id=None, status="WITHDRAWN", chargeback=False, atual="PENDENTE_ENVIO", pay_status="authorized",
             pay_envio="PENDENTE_ENVIO", parcelas=None, inst=1):
    parcelas = [{"payment_uid": "p", "numero": 1, "parcela_id": "c1", "valor": "100"}] if parcelas is None else parcelas
    return R.evaluate_transition({"batch_status": status, "tem_chargeback": chargeback}, baixa_id=baixa_id, status_atual=atual,
                                 payment_status=pay_status, payment_envio=pay_envio, parcelas_ca=parcelas,
                                 payment_uid="p", installment=inst)


@pytest.mark.parametrize("kw,status,enfileira", [
    ({}, "PENDENTE_ENVIO", True),
    ({"baixa_id": "b"}, "ENVIADO", False),
    ({"baixa_id": "b", "status": "REVERTED"}, "VERIFICAR_MANUAL", False),          # RN-15
    ({"baixa_id": "b", "chargeback": True}, "VERIFICAR_MANUAL", False),
    ({"chargeback": True}, "VERIFICAR_MANUAL", False),
    ({"pay_envio": "IGNORADO"}, "IGNORADO", False),                               # RN-09
    ({"pay_status": "refunded"}, "IGNORADO", False),
    ({"status": "AVAILABLE"}, "PENDENTE_ENVIO", False),                           # ainda na conta da Eskolare
    ({"parcelas": [{"payment_uid": None, "numero": 1, "parcela_id": "t"}]}, "VERIFICAR_MANUAL", False),   # RN-04
    ({"parcelas": []}, "PENDENTE_ENVIO", False),                                  # entrada ainda não criada
    ({"inst": 4}, "VERIFICAR_MANUAL", False),                                     # parcela inexistente
    ({"status": "COMPLETED"}, "PENDENTE_ENVIO", True),
])
def test_evaluate_transition(kw, status, enfileira):
    d = _decidir(**kw)
    assert d.status_envio == status and d.enfileirar is enfileira and (d.parcela_id == "c1") is enfileira


def test_falha_definitiva_nao_volta_sozinha_para_a_fila():
    assert _decidir(atual="ERRO") is None


def test_payload_bruto_mais_taxa():
    p = R.build_baixa_payload(valor_parcela=D("100.00"), taxa=D("4.50"), data=date(2026, 12, 1), conta_financeira="cf",
                              batch_number="SPL-1", installment=2, gross=D("100.00"), net=D("95.50"))
    assert p["composicao_valor"] == {"valor_bruto": 100.0, "taxa": 4.5, "desconto": 0, "juros": 0, "multa": 0}
    assert p["data_pagamento"] == "2026-12-01" and p["metodo_pagamento"] == "TRANSFERENCIA_BANCARIA"
    assert "parcela 2" in p["observacao"] and "95.50" in p["observacao"]
    for taxa in (D("-1"), D("100.00")):
        with pytest.raises(R.InconsistencyError):
            R.build_baixa_payload(valor_parcela=D("100"), taxa=taxa, data=date(2026, 1, 1), conta_financeira="c",
                                  batch_number="x", installment=1, gross=D("1"), net=D("1"))


def test_dados_sensiveis_nunca_entram():
    params = montar_params(F.SACADO[0])
    texto = str(params)
    assert "NAO GRAVAR" not in texto and "411111" not in texto and "s3" not in texto
    assert params["withdrawal_code"] == "WTD-1" and params["installment"] == 1
    assert montar_params({"uid": None}) is None


def test_agregar_usa_o_saque_da_venda():
    p = _agregado(F.parcela("SPL-X", 1, "withdrawn", "100", "4.5", antecipacao="2"))
    assert (p.gross, p.commission, p.anticipation, p.net) == (D("100"), D("4.5"), D("2"), D("93.5"))
    assert p.withdrawal_code == "WTD-1" and p.data_saque.date() == date(2026, 12, 1)
    assert _agregado(F.DISPONIVEL).data_saque is None
    chargeback = _agregado(F.SACADO + [F.tx("SPL-SACADO01", 1, "chargeback", "withdrawn", "10")])
    assert chargeback.tem_chargeback and not R.should_create_baixa(chargeback.batch_status, True, None)
