"""Conciliação: coluna Conta Azul (ca_status/ca_acao) e ações baixar/reenviar/recriar (RN-16, RN-17). Sem banco nem CA."""
from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import conciliacao as api
from app.core.security import require_auth
from app.services import conciliacao_acoes as A
from app.services import conciliacao_eskolare as c
from app.services.conta_azul.receitas import ContaAzulApiError

AMB = "development"


# --- ca_status / ca_acao -------------------------------------------------------------------------
def _ca(parcela: dict | None = None, pagamento: dict | None = None):
    p = {"batch_status": "WITHDRAWN", "n_chargeback": 0, "status_envio": "PENDENTE_ENVIO"} | (parcela or {})
    pg = {"status": "authorized", "status_envio": "ENVIADO"} | (pagamento or {})
    return c.ca_status_parcela(p, pg, AMB)


@pytest.mark.parametrize("parcela,pagamento,estado,acao", [
    ({}, {"status_envio": "PENDENTE_ENVIO"}, c.CA_NAO_ENVIADO, c.ACAO_ENVIAR),
    ({}, {"status_envio": "PENDENTE_ENVIO", "status": "cancelled"}, c.CA_NAO_ENVIADO, None),
    ({"batch_status": "REVERTED"}, {"status_envio": "PENDENTE_ENVIO"}, c.CA_NAO_ENVIADO, None),
    ({}, {}, c.CA_EM_ABERTO, c.ACAO_BAIXAR),                                   # sacada: pode dar baixa
    ({"batch_status": "COMPLETED"}, {}, c.CA_EM_ABERTO, c.ACAO_BAIXAR),
    ({"batch_status": "AVAILABLE"}, {}, c.CA_EM_ABERTO, None),                 # RN-02: ainda na Eskolare
    ({"batch_status": "PENDING"}, {}, c.CA_EM_ABERTO, None),
    ({"n_chargeback": 1}, {}, c.CA_EM_ABERTO, None),
    ({"conta_azul_baixa_id": "bx", "conta_azul_ambiente": AMB}, {}, c.CA_BAIXADO, None),
    ({"conta_azul_baixa_id": "bx", "conta_azul_ambiente": "production"}, {}, c.CA_EM_ABERTO, c.ACAO_BAIXAR),
    ({"job_status": "PENDING"}, {}, c.CA_ENVIANDO, None),
    ({"job_status": "RUNNING"}, {}, c.CA_ENVIANDO, None),
    ({}, {"status_envio": "ENVIANDO"}, c.CA_ENVIANDO, None),
    ({"status_envio": "ERRO"}, {}, c.CA_ERRO, c.ACAO_REENVIAR),
    ({}, {"status_envio": "ERRO"}, c.CA_ERRO, c.ACAO_REENVIAR),
    ({"status_envio": "VERIFICAR_MANUAL"}, {}, c.CA_VERIFICAR, None),          # chargeback: RN-15
    ({"status_envio": "IGNORADO"}, {}, c.CA_IGNORADO, None),
    ({}, {"status_envio": "IGNORADO"}, c.CA_IGNORADO, None),
])
def test_ca_status_e_acao(parcela, pagamento, estado, acao):
    e, _, a = _ca(parcela, pagamento)
    assert (e, a) == (estado, acao)


def test_precedencia_ignorado_verificar_erro_enviando_baixado():
    assert _ca({"status_envio": "ERRO"}, {"status_envio": "IGNORADO"})[0] == c.CA_IGNORADO
    assert _ca({"status_envio": "VERIFICAR_MANUAL"}, {"status_envio": "ERRO"})[0] == c.CA_VERIFICAR
    assert _ca({"status_envio": "ERRO", "job_status": "PENDING"})[0] == c.CA_ERRO
    assert _ca({"job_status": "RUNNING", "conta_azul_baixa_id": "bx"})[0] == c.CA_ENVIANDO


def test_motivo_vem_da_parcela_ou_do_job():
    assert _ca({"status_envio": "ERRO", "mensagem_erro": "HTTP 404"})[1] == "HTTP 404"
    assert _ca({"status_envio": "ERRO", "job_erro": "timeout"})[1] == "timeout"


def test_lista_tem_ca_e_kpis_ca():
    pg = {"payment_uid": "p1", "code": "ORD-A-001", "order_number": "ORD-A", "amount": 200, "installments": 2,
          "date_paid": None, "status": "authorized", "status_envio": "ENVIADO", "mensagem_erro": None}
    base = {"payment_uid": "p1", "batch_uid": "b", "batch_number": "SPL-A", "gross_amount": 100, "commission_amount": 4,
            "anticipation_amount": 0, "net_amount": 96, "n_tx": 2, "n_venda": 1, "n_comissao": 1, "n_chargeback": 0,
            "soma_venda": 100, "soma_comissao": 4, "soma_antecipacao": None, "status_envio": "PENDENTE_ENVIO"}
    todos = c.montar_pagamentos([pg], [base | {"installment": 1, "batch_status": "WITHDRAWN", "conta_azul_baixa_id": None},
                                       base | {"installment": 2, "batch_status": "WITHDRAWN", "conta_azul_baixa_id": "bx",
                                               "conta_azul_ambiente": AMB}], AMB)
    assert [p["ca_status"] for p in todos[0]["parcelas"]] == [c.CA_EM_ABERTO, c.CA_BAIXADO]
    assert "status_envio" not in todos[0] and "status_envio" not in todos[0]["parcelas"][0]
    with patch.object(c, "_todos", return_value=todos):
        r = c.listar(ca_status=[c.CA_BAIXADO])
    assert r["kpis_ca"] == {c.CA_EM_ABERTO: 1, c.CA_BAIXADO: 1} and r["total"] == 1


# --- ações ---------------------------------------------------------------------------------------
def _linha(**k) -> dict:
    """Linha como sai de _carregar: parcela sacada, entrada criada, sem baixa."""
    return {"id": 7, "batch_uid": "b", "installment": 1, "batch_number": "SPL-5SHQQA3", "batch_status": "WITHDRAWN",
            "tem_chargeback": False, "status_envio": "PENDENTE_ENVIO", "mensagem_erro": None, "conta_azul_baixa_id": None,
            "conta_azul_ambiente": None, "payment_uid": "p1", "code": "ORD-377WYST-001", "payment_status": "authorized",
            "payment_envio": "ENVIADO", "payment_erro": None, "job_id": None, "job_status": None, "job_erro": None,
            "conta_azul_parcelas": [{"payment_uid": "p1", "numero": 1, "parcela_id": "par-1", "evento_id": "ev-1"}]} | k


@pytest.fixture
def acao():
    """Ambiente de teste, envio real liberado, banco e CA simulados."""
    with patch.object(A, "get_settings", return_value=MagicMock(env=AMB, dry_run=False)), \
         patch.object(A, "_exigir_envio_real") as exigir, \
         patch.object(A, "_enfileirar_agora", return_value=42) as enfileirar, \
         patch.object(A, "SessionLocal") as sessao, \
         patch.object(A.conciliacao, "limpar_cache"), \
         patch.object(A.ca_baixas, "parcela_existe", return_value=True) as existe, \
         patch.object(A.ca_baixas, "baixa_existente", return_value=None) as baixa, \
         patch.object(A, "listar_parcelas_evento", return_value=[]) as listar:
        yield {"exigir": exigir, "enfileirar": enfileirar, "sessao": sessao, "existe": existe,
               "baixa": baixa, "listar": listar}


def test_baixar_sacada_poe_na_fila(acao):
    with patch.object(A, "_carregar", return_value=_linha()):
        assert A.baixar("b", 1) == {"resultado": "na_fila", "job_id": 42}
    acao["exigir"].assert_called_once()


def test_baixar_clique_duplo_devolve_o_mesmo_job(acao):
    with patch.object(A, "_carregar", return_value=_linha(job_id=9, job_status="RUNNING")):
        assert A.baixar("b", 1) == {"resultado": "na_fila", "job_id": 9}
    acao["enfileirar"].assert_not_called()


def test_baixar_ja_baixada_nao_faz_nada(acao):
    with patch.object(A, "_carregar", return_value=_linha(conta_azul_baixa_id="bx", conta_azul_ambiente=AMB)):
        assert A.baixar("b", 1)["resultado"] == "ja_feito"
    acao["enfileirar"].assert_not_called()


@pytest.mark.parametrize("ajuste,trecho", [
    ({"batch_status": "PENDING"}, "ainda não sacou"),
    ({"batch_status": "AVAILABLE"}, "ainda não sacou"),
    ({"payment_envio": "PENDENTE_ENVIO"}, "envie o pedido"),
    ({"status_envio": "ERRO"}, "Reenviar"),
])
def test_baixar_recusa_com_motivo(acao, ajuste, trecho):
    with patch.object(A, "_carregar", return_value=_linha(**ajuste)), pytest.raises(A.AcaoInvalidaError, match=trecho):
        A.baixar("b", 1)
    acao["enfileirar"].assert_not_called()


def test_dry_run_recusa_acao_que_grava():
    with patch.object(A, "get_settings", return_value=MagicMock(dry_run=True)), \
         pytest.raises(A.AcaoInvalidaError, match="simulação"):
        A._exigir_envio_real()


def test_reenviar_envio_com_erro_manda_para_o_envio(acao):
    with patch.object(A, "_carregar", return_value=_linha(payment_envio="ERRO")):
        assert A.reenviar("b", 1)["resultado"] == "enviar"
    acao["existe"].assert_not_called()


def test_reenviar_parcela_ja_baixada_no_ca_so_grava_o_id(acao):
    acao["baixa"].return_value = "bx-manual"
    with patch.object(A, "_carregar", return_value=_linha(status_envio="ERRO")):
        assert A.reenviar("b", 1) == {"resultado": "ja_feito", "baixa_id": "bx-manual"}
    acao["enfileirar"].assert_not_called()


def test_reenviar_sem_baixa_volta_para_a_fila(acao):
    with patch.object(A, "_carregar", return_value=_linha(status_envio="ERRO")):
        assert A.reenviar("b", 1) == {"resultado": "na_fila", "job_id": 42}


def test_reenviar_erro_antigo_de_parcela_nao_sacada_nao_da_baixa(acao):
    with patch.object(A, "_carregar", return_value=_linha(status_envio="ERRO", batch_status="AVAILABLE")), \
         pytest.raises(A.AcaoInvalidaError, match="ainda não sacou"):
        A.reenviar("b", 1)
    acao["enfileirar"].assert_not_called()


def test_reenviar_parcela_apagada_no_ca(acao):
    """≈ SPL-5SHQQA3: GET da parcela 404 e o evento ficou sem parcelas."""
    acao["existe"].return_value = False
    with patch.object(A, "_carregar", return_value=_linha(status_envio="ERRO")):
        r = A.reenviar("b", 1)
    assert r["resultado"] == "entrada_apagada" and r["code"] == "ORD-377WYST-001"
    acao["listar"].assert_called_once_with("ev-1")
    acao["baixa"].assert_not_called()
    acao["enfileirar"].assert_not_called()


def test_reenviar_404_mas_presente_no_evento_nao_conclui_que_sumiu(acao):
    acao["existe"].return_value = False
    acao["listar"].return_value = [{"id": "par-1"}]
    with patch.object(A, "_carregar", return_value=_linha(status_envio="ERRO")):
        assert A.reenviar("b", 1)["resultado"] == "na_fila"


def test_parcela_existe_trata_404():
    from app.services.conta_azul import baixas as B
    with patch.object(B, "_request", side_effect=ContaAzulApiError(404, "nao", "x")):
        assert B.parcela_existe("p") is False
    with patch.object(B, "_request", side_effect=ContaAzulApiError(500, "erro", "x")), pytest.raises(ContaAzulApiError):
        B.parcela_existe("p")
    with patch.object(B, "_request"):
        assert B.parcela_existe("p") is True


def _sessao_recriar(acao, entradas, rodando=0):
    s = acao["sessao"].return_value.__enter__.return_value
    s.execute.return_value.mappings.return_value.first.return_value = {
        "payment_uid": "p1", "code": "ORD-377WYST-001", "status_envio": "ENVIADO", "conta_azul_ambiente": AMB,
        "order_uid": "o1", "conta_azul_parcelas": entradas}
    s.execute.return_value.scalar.return_value = rodando
    return s


def test_recriar_esquece_so_a_entrada_deste_pagamento(acao):
    outra = {"payment_uid": "p2", "numero": 1, "parcela_id": "par-9", "evento_id": "ev-9"}
    s = _sessao_recriar(acao, _linha()["conta_azul_parcelas"] + [outra])
    r = A.recriar("ORD-377WYST-001")
    assert r["resultado"] == "pronto_para_enviar" and r["parcelas"] == 1
    sqls = [str(chamada.args[0]) for chamada in s.execute.call_args_list]
    assert any("DELETE FROM public.outbox_jobs" in q for q in sqls)
    update_order = next(ch for ch in s.execute.call_args_list if "UPDATE public.eskolare_orders" in str(ch.args[0]))
    assert '"par-9"' in update_order.args[1]["j"] and "par-1" not in update_order.args[1]["j"]
    assert update_order.args[1]["ev"] == "ev-9"
    s.commit.assert_called()


def test_recriar_recusa_se_alguma_parcela_ainda_existe(acao):
    """RN-17: recriar com a parcela viva duplicaria a receita."""
    acao["listar"].return_value = [{"id": "par-1"}]
    s = _sessao_recriar(acao, _linha()["conta_azul_parcelas"])
    with pytest.raises(A.AcaoInvalidaError, match="duplicaria"):
        A.recriar("ORD-377WYST-001")
    assert not any("DELETE" in str(ch.args[0]) for ch in s.execute.call_args_list)


def test_recriar_recusa_com_baixa_rodando(acao):
    _sessao_recriar(acao, _linha()["conta_azul_parcelas"], rodando=1)
    with pytest.raises(A.AcaoInvalidaError, match="processada agora"):
        A.recriar("ORD-377WYST-001")


def test_recriar_sem_entrada(acao):
    _sessao_recriar(acao, [])
    with pytest.raises(A.AcaoInvalidaError, match="Enviar"):
        A.recriar("ORD-377WYST-001")


# --- rotas ---------------------------------------------------------------------------------------
BASE = "/api/v1/conciliacao-eskolare"
UID = "11111111-1111-1111-1111-111111111111"


@pytest.fixture
def cliente():
    app = FastAPI()
    app.include_router(api.router)
    return TestClient(app)


@pytest.mark.parametrize("metodo,rota", [("POST", f"/parcelas/{UID}/1/baixar"), ("POST", f"/parcelas/{UID}/1/reenviar"),
                                         ("POST", "/pagamentos/ORD-X-001/recriar"), ("GET", "/jobs/1")])
def test_acoes_exigem_jwt(cliente, metodo, rota):
    assert cliente.request(metodo, BASE + rota).status_code == 401


def test_rotas_das_acoes(cliente):
    cliente.app.dependency_overrides[require_auth] = lambda: {"sub": "t"}
    with patch.object(A, "baixar", return_value={"resultado": "na_fila", "job_id": 3}) as baixar, \
         patch.object(A, "reenviar", side_effect=A.AcaoInvalidaError("ainda não sacou")), \
         patch.object(A, "recriar", side_effect=A.NaoEncontradoError("Pagamento não encontrado.")), \
         patch.object(A, "status_job", return_value=None):
        assert cliente.post(f"{BASE}/parcelas/{UID}/2/baixar").json()["job_id"] == 3
        baixar.assert_called_once_with(UID, 2)
        r = cliente.post(f"{BASE}/parcelas/{UID}/1/reenviar")
        assert r.status_code == 409 and r.json()["detail"] == "ainda não sacou"
        assert cliente.post(f"{BASE}/pagamentos/ORD-X-001/recriar").status_code == 404
        assert cliente.get(f"{BASE}/jobs/5").status_code == 404
    with patch.object(A, "baixar", side_effect=ContaAzulApiError(500, "x", "y")):
        assert cliente.post(f"{BASE}/parcelas/{UID}/1/baixar").status_code == 502
    with patch.object(c, "listar", return_value={"results": []}) as listar:
        cliente.get(f"{BASE}/pagamentos", params={"ca_status": ["ERRO"]})
        assert listar.call_args.kwargs["ca_status"] == ["ERRO"]


# --- envio bloqueado: o motivo no lugar do botão (mesma regra do envio) ----------------------------
PG_OK = {"payment_uid": "p1", "code": "ORD-B-001", "order_number": "ORD-B", "amount": 100, "installments": 1, "date_paid": None,
         "status": "authorized", "status_envio": "PENDENTE_ENVIO", "mensagem_erro": None, "order_uid": "o1",
         "order_status": "delivered", "order_envio": "PENDENTE_ENVIO", "no_corte": True,
         "customer_name": "Maria Souza", "order_date": None, "itens": ["Livro A", "Apostila B"]}
PARC = {"payment_uid": "p1", "batch_uid": "b", "installment": 1, "batch_number": "SPL-B", "batch_status": "WITHDRAWN",
        "gross_amount": 100, "commission_amount": 4, "anticipation_amount": 0, "net_amount": 96, "conta_azul_baixa_id": None,
        "n_tx": 2, "n_venda": 1, "n_comissao": 1, "n_chargeback": 0, "soma_venda": 100, "soma_comissao": 4,
        "soma_antecipacao": None, "status_envio": "PENDENTE_ENVIO"}


@pytest.mark.parametrize("ajuste,motivo", [
    ({"order_uid": None, "order_status": None}, "pedido ainda não sincronizado"),   # ≈ ORD-64XD5CG-001
    ({"order_status": "pending"}, "pedido não faturado nem entregue"),
    ({"no_corte": False}, "pedido anterior à data de corte"),
])
def test_envio_bloqueado_vira_motivo_sem_botao(ajuste, motivo):
    pg = c.montar_pagamentos([PG_OK | ajuste], [PARC], AMB)[0]
    p = pg["parcelas"][0]
    assert (p["ca_status"], p["ca_acao"], p["ca_motivo"]) == (c.CA_NAO_ENVIADO, None, motivo)
    assert pg["envio_bloqueado"] == motivo and pg["pode_enviar"] is False


def test_pagamento_apto_tem_botao_e_dados_do_pedido():
    pg = c.montar_pagamentos([PG_OK], [PARC], AMB)[0]
    assert pg["parcelas"][0]["ca_acao"] == c.ACAO_ENVIAR and pg["pode_enviar"] and pg["envio_bloqueado"] is None
    assert pg["customer_name"] == "Maria Souza" and pg["itens"] == ["Livro A", "Apostila B"]
    assert not {"order_uid", "order_status", "no_corte", "status_envio"} & pg.keys()   # internos não vão para a tela


def test_pagamento_ja_enviado_nao_e_bloqueado():
    pg = c.montar_pagamentos([PG_OK | {"status_envio": "ENVIADO", "order_uid": None, "order_status": None}], [PARC], AMB)[0]
    assert pg["envio_bloqueado"] is None and pg["parcelas"][0]["ca_status"] == c.CA_EM_ABERTO


def test_busca_por_responsavel_e_produto():
    todos = c.montar_pagamentos([PG_OK], [PARC], AMB)
    for termo in ("maria", "apostila"):
        assert len(c.filtrar(todos, termo, None, None)[0]) == 1
    assert c.filtrar(todos, "joão", None, None)[0] == []


def test_entrada_ca_do_pagamento():
    entradas = [{"payment_uid": "p1", "evento_id": "ev"}, {"payment_uid": "p1", "evento_id": "ev"}, {"payment_uid": "p2", "evento_id": "x"}]
    assert c._entrada_ca(entradas, "p1") == {"evento_id": "ev", "parcelas": 2}
    assert c._entrada_ca(entradas, "p9") is None and c._entrada_ca(None, "p1") is None
