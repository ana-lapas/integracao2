"""Conciliação Eskolare: regras por parcela e por pagamento, filtros, cache e rotas. Sem banco real.

As fixtures do prompt (ORD-3U44TY4-001, ORD-3U44TFW-001, TUI-378ELGC-007) não existem nesta
escola; os cenários abaixo reproduzem os mesmos casos com dados fictícios.
"""
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import conciliacao as api
from app.core.security import require_auth
from app.services import conciliacao_eskolare as c

D = Decimal


def parcela(n: int, *, pagamento: str = "p1", status: str = "WITHDRAWN", gross: str = "100.00",
            comissao: str = "4.50", antecipacao: str = "0", net: str | None = None, **tx) -> dict:
    """Parcela como sai do SQL: valores gravados + agregados das transações (coerentes por padrão)."""
    g, co, an = D(gross), D(comissao), D(antecipacao)
    base = {"payment_uid": pagamento, "batch_uid": f"b-{pagamento}", "installment": n, "batch_number": f"SPL-{pagamento.upper()}",
            "batch_status": status, "gross_amount": g, "commission_amount": co, "anticipation_amount": an,
            "net_amount": D(net) if net is not None else g - co - an, "conta_azul_baixa_id": None,
            "status_envio": "PENDENTE_ENVIO", "mensagem_erro": None,
            "n_tx": 2 + (an > 0), "n_venda": 1, "n_comissao": 1, "n_chargeback": 0,
            "soma_venda": g, "soma_comissao": co, "soma_antecipacao": an if an > 0 else None}
    return base | tx


def pagamento(uid: str = "p1", code: str = "ORD-TESTE-001", parcelas: int = 1, amount: str = "100.00") -> dict:
    return {"payment_uid": uid, "code": code, "order_number": code[:-4], "amount": D(amount),
            "installments": parcelas, "date_paid": None}


# --- por parcela ------------------------------------------------------------------------------
@pytest.mark.parametrize("ajuste,esperado", [
    ({}, c.OK),
    ({"anticipation_amount": D("2.00"), "soma_antecipacao": D("2.00"), "net_amount": D("93.50")}, c.OK),
    ({"n_tx": 0, "n_venda": 0}, c.SEM_TX),
    ({"n_chargeback": 1}, c.CHARGEBACK),
    ({"batch_status": "REVERTED"}, c.REVERTIDO),
    ({"n_comissao": 0}, c.TX_INCOMPLETAS),
    ({"soma_venda": D("99.00")}, c.DIVERGENTE_VALOR),
    ({"soma_comissao": D("5.00")}, c.DIVERGENTE_TAXA),
    ({"soma_antecipacao": D("1.00")}, c.DIVERGENTE_TAXA),
    # Líquido = bruto − comissão − ANTECIPAÇÃO: ignorar a antecipação marcaria isto como erro
    ({"anticipation_amount": D("2.00"), "soma_antecipacao": D("2.00"), "net_amount": D("95.50")}, c.NET_INCONSISTENTE),
    ({"soma_venda": D("100.01")}, c.OK),   # 1 centavo é arredondamento, não divergência
])
def test_recon_parcela(ajuste, esperado):
    assert c.recon_parcela(parcela(1) | ajuste) == esperado


def test_chargeback_vence_revertido_e_revertido_vence_valores():
    assert c.recon_parcela(parcela(1, batch_status="REVERTED", n_chargeback=1)) == c.CHARGEBACK
    assert c.recon_parcela(parcela(1, batch_status="REVERTED", soma_venda=D("1"))) == c.REVERTIDO


# --- por pagamento (cenários equivalentes aos do prompt) ----------------------------------------
def _montar(pg: dict, parcelas: list[dict]) -> dict:
    return c.montar_pagamentos([pg], parcelas)[0]


def test_pagamento_6x_ok_tem_6_parcelas_em_ordem():
    """≈ ORD-3U44TY4-001: 1 cabeçalho + 6 linhas, 1/6..6/6."""
    pg = _montar(pagamento(parcelas=6, amount="600.00"), [parcela(i) for i in range(1, 7)])
    assert pg["recon_status"] == c.OK
    assert [p["installment"] for p in pg["parcelas"]] == [1, 2, 3, 4, 5, 6]
    assert all(p["recon_status"] == c.OK for p in pg["parcelas"])
    assert "soma_venda" not in pg["parcelas"][0]   # agregados só servem para classificar


def test_pagamento_revertido_e_amarelo():
    """≈ ORD-3U44TFW-001 (SPL-3GL99TQ revertido): cabeçalho e linha âmbar."""
    pg = _montar(pagamento(), [parcela(1, status="REVERTED")])
    assert pg["recon_status"] == c.REVERTIDO and pg["parcelas"][0]["recon_status"] == c.REVERTIDO


def test_pagamento_pendente_e_verde():
    """≈ TUI-378ELGC-007 (SPL-64XVVSK pending): ainda não sacado não é erro."""
    pg = _montar(pagamento(), [parcela(1, status="PENDING")])
    assert pg["recon_status"] == c.OK


@pytest.mark.parametrize("parcelas,amount,esperado", [
    ([], "100.00", c.SEM_BATCHES),
    ([1], "200.00", c.DIVERGENTE_VALOR),
    ([1, 2], "200.00", c.DIVERGENTE_INSTALLMENTS),   # pagamento 1x com 2 parcelas
])
def test_divergencias_do_pagamento(parcelas, amount, esperado):
    assert _montar(pagamento(amount=amount), [parcela(i) for i in parcelas])["recon_status"] == esperado


def test_parcela_vermelha_nao_deixa_o_cabecalho_verde():
    pg = _montar(pagamento(parcelas=2, amount="200.00"), [parcela(1), parcela(2, n_chargeback=1)])
    assert pg["recon_status"] == c.COM_PENDENCIA


def test_parcela_de_pagamento_fora_do_universo_e_descartada():
    pg = c.montar_pagamentos([pagamento()], [parcela(1), parcela(1, pagamento="outro")])[0]
    assert len(pg["parcelas"]) == 1


# --- filtros -----------------------------------------------------------------------------------
@pytest.fixture
def todos():
    return c.montar_pagamentos(
        [pagamento("a", "ORD-AAA-001"), pagamento("b", "ORD-BBB-001", parcelas=2, amount="200.00")],
        [parcela(1, pagamento="a"), parcela(1, pagamento="b", status="PENDING"), parcela(2, pagamento="b", n_chargeback=1)])


def test_busca_por_codigo_pedido_ou_batch(todos):
    for termo in ("aaa-001", "ORD-AAA", "spl-a"):
        assert [p["code"] for p in c.filtrar(todos, termo, None, None)[0]] == ["ORD-AAA-001"]


def test_filtro_de_recon_vale_pela_parcela_e_kpis_contam_antes_dele(todos):
    achados, kpis = c.filtrar(todos, None, [c.CHARGEBACK], None)
    assert [p["code"] for p in achados] == ["ORD-BBB-001"]
    assert kpis == {c.OK: 1, c.COM_PENDENCIA: 1}


def test_filtro_por_batch_status(todos):
    assert [p["code"] for p in c.filtrar(todos, None, None, ["PENDING"])[0]] == ["ORD-BBB-001"]


def test_listar_pagina_por_pagamento(todos):
    with patch.object(c, "_todos", return_value=todos):
        r = c.listar(limit=1, offset=0)
    # Ordem por prioridade: o BBB tem chargeback (VERIFICAR), passa à frente do AAA (só aguardando)
    assert r["total"] == 2 and [p["code"] for p in r["results"]] == ["ORD-BBB-001"]
    assert len(r["results"][0]["parcelas"]) == 2   # o pagamento vem inteiro


# --- cache ---------------------------------------------------------------------------------------
def test_cache_de_60s_e_limpeza():
    c.limpar_cache()
    calcular = MagicMock(return_value=[1])
    assert c._em_cache(("x",), calcular) == [1] and c._em_cache(("x",), calcular) == [1]
    assert calcular.call_count == 1
    with patch.object(c.time, "monotonic", return_value=c.time.monotonic() + c.CACHE_TTL_S + 1):
        c._em_cache(("x",), calcular)
    assert calcular.call_count == 2
    c.limpar_cache()
    c._em_cache(("x",), calcular)
    assert calcular.call_count == 3
    c.limpar_cache()


@pytest.fixture
def base_limpa():
    c.limpar_cache()
    c._base.update(valor=None, em=0.0, valido=False)
    yield
    c.limpar_cache()


def test_lista_espera_so_na_1a_vez_e_depois_de_invalidar(base_limpa):
    calcular = MagicMock(side_effect=[["v1"], ["v2"]])
    assert c._base_em_cache(calcular) == ["v1"]
    assert c._base_em_cache(calcular) == ["v1"] and calcular.call_count == 1   # fresco: cache
    c.limpar_cache()                                                              # sync terminou
    assert c._base_em_cache(calcular) == ["v2"]                                   # espera o dado novo


def test_lista_expirada_devolve_a_anterior_e_atualiza_por_tras(base_limpa):
    calcular = MagicMock(side_effect=[["v1"], ["v2"]])
    c._base_em_cache(calcular)
    c.limpar_cache(suave=True)                       # worker deu baixas (ou passaram 60 s)
    with patch.object(c.threading, "Thread") as thread:
        assert c._base_em_cache(calcular) == ["v1"]  # na hora, sem esperar
    thread.assert_called_once()
    alvo = thread.call_args.kwargs
    alvo["target"](*alvo["args"])                    # roda o recálculo "de fundo"
    assert c._base_em_cache(calcular) == ["v2"]


def test_calculo_invalidado_no_meio_nao_fica_valido(base_limpa):
    def calcular():
        c.limpar_cache()                             # o sync terminou enquanto calculava
        return ["antes do sync"]
    assert c._base_em_cache(calcular) == ["antes do sync"]
    assert c._base["valido"] is False                # a próxima leitura recalcula


def test_contexto_calcula_a_divergencia():
    c.limpar_cache()
    linha = {"code": "ORD-X-001", "payment_uid": "p1", "amount": D("100.00"), "soma_bruto": D("99.50"), "soma_liquido": D("95.00")}
    sessao = MagicMock()
    sessao.__enter__.return_value.execute.return_value.mappings.return_value.first.return_value = linha
    with patch.object(c, "SessionLocal", return_value=sessao):
        assert c.contexto_pagamento("ORD-X-001")["divergencia_valor"] == D("-0.50")
    c.limpar_cache()


# --- rotas ---------------------------------------------------------------------------------------
@pytest.fixture
def cliente():
    app = FastAPI()
    app.include_router(api.router)
    return TestClient(app)


BASE = "/api/v1/conciliacao-eskolare"
UID = "11111111-1111-1111-1111-111111111111"


@pytest.mark.parametrize("rota", ["/pagamentos", "/pagamentos/ORD-X-001", f"/parcelas/{UID}/1/transacoes"])
def test_rotas_exigem_jwt(cliente, rota):
    assert cliente.get(BASE + rota).status_code == 401


def test_rotas(cliente):
    cliente.app.dependency_overrides[require_auth] = lambda: {"sub": "t"}
    with patch.object(c, "listar", return_value={"results": [], "total": 0}) as listar, \
         patch.object(c, "contexto_pagamento", return_value=None), \
         patch.object(c, "transacoes_parcela", return_value=[{"event": "sale"}]) as txs:
        assert cliente.get(f"{BASE}/pagamentos", params={"recon_status": ["OK", "CHARGEBACK"], "busca": "ord"}).status_code == 200
        assert listar.call_args.kwargs["recon_status"] == ["OK", "CHARGEBACK"]
        assert cliente.get(f"{BASE}/pagamentos/ORD-NAO-EXISTE").status_code == 404
        assert cliente.get(f"{BASE}/parcelas/{UID}/2/transacoes").json() == {"results": [{"event": "sale"}]}
        txs.assert_called_once_with(UID, 2)
        assert cliente.get(f"{BASE}/parcelas/nao-e-uuid/1/transacoes").status_code == 422



# --- estado consolidado (SPEC_UI_CONCILIACAO §2.3) ------------------------------------------------
@pytest.mark.parametrize("p,esperado", [
    ({"recon_status": c.CHARGEBACK, "ca_status": c.CA_BAIXADO}, "VERIFICAR"),
    ({"recon_status": c.OK, "ca_status": c.CA_VERIFICAR}, "VERIFICAR"),
    ({"recon_status": c.OK, "ca_status": c.CA_ERRO, "ca_motivo": 'Erro no Conta Azul (criar_baixa, HTTP 404): {"error":"Parcela não encontrada"}'}, "APAGADA"),
    ({"recon_status": c.OK, "ca_status": c.CA_ERRO, "ca_motivo": "A parcela foi apagada no Conta Azul (...)"}, "APAGADA"),
    ({"recon_status": c.OK, "ca_status": c.CA_ERRO, "ca_motivo": "HTTP 400: payload"}, "ERRO_CA"),
    ({"recon_status": c.DIVERGENTE_VALOR, "ca_status": c.CA_BAIXADO}, "DIVERGENTE"),
    ({"recon_status": c.REVERTIDO, "batch_status": "REVERTED", "ca_status": c.CA_IGNORADO}, "ESTORNADO"),
    ({"recon_status": c.OK, "ca_status": c.CA_ENVIANDO}, "PROCESSANDO"),
    ({"recon_status": c.OK, "ca_status": c.CA_BAIXADO, "batch_status": "WITHDRAWN"}, "CONCLUIDO"),
    ({"recon_status": c.OK, "ca_status": c.CA_EM_ABERTO, "ca_acao": c.ACAO_BAIXAR, "batch_status": "WITHDRAWN"}, "PRONTO_BAIXA"),
    ({"recon_status": c.OK, "ca_status": c.CA_NAO_ENVIADO, "ca_acao": c.ACAO_ENVIAR, "batch_status": "PENDING"}, "PRONTO_ENVIO"),
    ({"recon_status": c.OK, "ca_status": c.CA_NAO_ENVIADO, "ca_motivo": "pedido não faturado nem entregue"}, "BLOQUEADO"),
    ({"recon_status": c.OK, "ca_status": c.CA_EM_ABERTO, "batch_status": "AVAILABLE"}, "AGUARDANDO_SAQUE"),
    ({"recon_status": c.OK, "ca_status": c.CA_EM_ABERTO, "batch_status": "PENDING"}, "AGUARDANDO_LIBERACAO"),
    ({"recon_status": c.SEM_TX, "ca_status": c.CA_EM_ABERTO, "batch_status": "PENDING"}, "AGUARDANDO_LIBERACAO"),
])
def test_estado_parcela(p, esperado):
    assert c.estado_parcela(p) == esperado


def _pg_doze() -> dict:
    """12x real (SPL-46FJ8XV): 1-9 sacadas e baixadas, 10 disponível, 11-12 pendentes."""
    pg = pagamento("p12", "ORD-DOZE-001", parcelas=12, amount="1200.00") | {
        "status": "authorized", "status_envio": "ENVIADO"}
    ps = [parcela(i, pagamento="p12", conta_azul_baixa_id=f"bx{i}", conta_azul_ambiente="development") for i in range(1, 10)]
    ps += [parcela(10, pagamento="p12", status="AVAILABLE")]
    ps += [parcela(i, pagamento="p12", status="PENDING") for i in (11, 12)]
    return c.montar_pagamentos([pg], ps, "development")[0]


def test_progresso_e_prioridade_do_pagamento():
    pg = _pg_doze()
    assert pg["progresso"] == {"CONCLUIDO": 9, "AGUARDANDO_SAQUE": 1, "AGUARDANDO_LIBERACAO": 2}
    assert pg["prioridade"] == c.PRIORIDADE["AGUARDANDO_SAQUE"]
    assert {"withdrawal_code", "data_liquidacao", "estado"} <= pg["parcelas"][0].keys()


def test_listar_ordena_por_prioridade_e_filtra_por_estado():
    ok = _pg_doze()
    erro = c.montar_pagamentos([pagamento("pe", "ORD-ERRO-001") | {"status": "authorized", "status_envio": "ENVIADO"}],
                               [parcela(1, pagamento="pe", status_envio="ERRO", mensagem_erro="HTTP 503")], "development")[0]
    with patch.object(c, "_todos", return_value=[ok, erro]):
        r = c.listar()
        assert [p["code"] for p in r["results"]] == ["ORD-ERRO-001", "ORD-DOZE-001"]   # problema primeiro
        assert r["kpis_estado"] == {"CONCLUIDO": 9, "AGUARDANDO_SAQUE": 1, "AGUARDANDO_LIBERACAO": 2, "ERRO_CA": 1}
        f = c.listar(estado=["ERRO_CA"])
        assert [p["code"] for p in f["results"]] == ["ORD-ERRO-001"] and f["kpis_estado"]["CONCLUIDO"] == 9   # kpis antes do filtro


def test_transacoes_de_varias_parcelas_numa_query():
    c.limpar_cache()
    linhas = [{"installment": 2, "eskolare_uid": "t2", "event": "commission-payable"},
              {"installment": 1, "eskolare_uid": "t1", "event": "sale"},
              {"installment": 2, "eskolare_uid": "t3", "event": "sale"}]
    sessao = MagicMock()
    sessao.__enter__.return_value.execute.return_value.mappings.return_value.all.return_value = linhas
    with patch.object(c, "SessionLocal", return_value=sessao):
        r = c.transacoes_parcelas("b", [2, 1, 3])
    assert [t["eskolare_uid"] for t in r[2]] == ["t3", "t2"]          # venda antes da comissão
    assert r[1][0]["eskolare_uid"] == "t1" and r[3] == []            # parcela sem transação: lista vazia
    assert sessao.__enter__.return_value.execute.call_count == 1      # uma query para o grupo
    c.limpar_cache()


def test_rota_transacoes_do_grupo(cliente):
    cliente.app.dependency_overrides[require_auth] = lambda: {"sub": "t"}
    with patch.object(c, "transacoes_parcelas", return_value={1: [], 2: []}) as txs:
        r = cliente.get(f"{BASE}/parcelas/{UID}/transacoes", params={"installment": [1, 2]})
    assert r.status_code == 200 and r.json() == {"results": {"1": [], "2": []}}
    txs.assert_called_once_with(UID, [1, 2])
    assert cliente.get(f"{BASE}/parcelas/{UID}/transacoes").status_code == 422   # sem parcelas
