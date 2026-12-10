"""Testes de receitas.py: regras puras + chamadas HTTP com httpx.MockTransport (sem CA real, sem banco)."""
import json
from datetime import date
from decimal import Decimal
from unittest.mock import MagicMock, patch

import httpx
import pytest

from app.services.conta_azul import receitas as ca


def _groups(*linhas):
    return [{"lines": [{"line_total": v, "product": {"title": t}} for t, v in linhas]}]


@pytest.fixture
def http():
    """Instala um MockTransport; devolve a lista de requests feitos e o setter de respostas."""
    chamadas: list[httpx.Request] = []
    respostas: list = []

    def handler(req: httpx.Request) -> httpx.Response:
        chamadas.append(req)
        r = respostas.pop(0)
        return r(req) if callable(r) else r

    antigo = ca._HTTP
    ca._HTTP = httpx.Client(base_url="https://ca.test", transport=httpx.MockTransport(handler))
    with patch.object(ca, "_get_valid_access_token", return_value="tok"), \
         patch.object(ca, "_log_erro_ca") as log_erro, \
         patch.object(ca, "dry_run", return_value=False), \
         patch.object(ca.time, "sleep"):
        yield {"chamadas": chamadas, "respostas": respostas, "log_erro": log_erro}
    ca._HTTP = antigo


# --- parcelas -------------------------------------------------------------------------------
def test_montar_parcelas_a_vista():
    p = ca.montar_parcelas(Decimal("94.80"), 1, Decimal("94.80"), date(2026, 3, 10))
    assert p == [{"numero": 1, "total_parcelas": 1, "vencimento": date(2026, 3, 10), "valor": Decimal("94.80")}]


def test_montar_parcelas_ultima_absorve_centavos():
    p = ca.montar_parcelas(Decimal("94.80"), 3, Decimal("31.59"), date(2026, 1, 15))
    assert [x["valor"] for x in p] == [Decimal("31.59"), Decimal("31.59"), Decimal("31.62")]
    assert sum(x["valor"] for x in p) == Decimal("94.80")
    assert [x["vencimento"] for x in p] == [date(2026, 1, 15), date(2026, 2, 15), date(2026, 3, 15)]
    assert {x["total_parcelas"] for x in p} == {3}


def test_montar_parcelas_sem_installment_amount_divide_igual():
    p = ca.montar_parcelas(Decimal("100"), 3, None, date(2026, 1, 1))
    assert [x["valor"] for x in p] == [Decimal("33.33"), Decimal("33.33"), Decimal("33.34")]


def test_somar_meses_limita_fim_do_mes():
    assert ca._somar_meses(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert ca._somar_meses(date(2026, 11, 30), 3) == date(2027, 2, 28)


def test_data_local_usa_fuso_da_escola():
    from datetime import datetime, timezone
    # 02:00 UTC = 22:00 do dia anterior em Campo Grande (UTC−4)
    assert ca.data_local(datetime(2026, 3, 1, 2, 0, tzinfo=timezone.utc)) == date(2026, 2, 28)


# --- descrição e categoria -------------------------------------------------------------------
def test_montar_descricao_lista_todos_os_itens():
    d = ca.montar_descricao("Joice Souza", "968638755991-01",
                            _groups(("Agenda 2026", "30"), ("Camiseta Polo", "50"), ("Agenda 2026", "30")))
    assert d == "JOICE SOUZA - 968638755991-01 | Agenda 2026, Camiseta Polo"


def test_montar_descricao_trunca_por_item_inteiro():
    titulos = [(f"Material Didático Completo Volume {i} - Anual", "10") for i in range(10)]
    d = ca.montar_descricao("Maria", "123-01", _groups(*titulos))
    assert len(d) <= ca.DESCRICAO_MAX
    assert d.endswith(" itens)")
    corpo = d.split(" | ", 1)[1].rsplit(" (+", 1)[0]
    assert all(t in [x[0] for x in titulos] for t in corpo.split(", "))   # nenhum título cortado
    restantes = int(d.rsplit("(+", 1)[1].split()[0])
    assert len(corpo.split(", ")) + restantes == 10


def test_montar_descricao_sem_linhas():
    assert ca.montar_descricao("Ana", "1-01", []) == "ANA - 1-01"


def test_escolher_categoria_usa_item_mais_caro():
    mapear = MagicMock(return_value=("cat-material", True))
    groups = _groups(("Agenda", "30.00"), ("Material Didático", "900.00"))
    groups[0]["lines"][1]["product"]["uid"] = "uid-material"
    assert ca.escolher_categoria(groups, "padrao", mapear) == ("cat-material", True)
    mapear.assert_called_once_with("Material Didático", "uid-material", "padrao")


def test_escolher_categoria_sem_linhas_usa_padrao():
    assert ca.escolher_categoria([], "padrao", MagicMock()) == ("padrao", False)


def test_metodo_pagamento_ca():
    assert ca.metodo_pagamento_ca({"group": "pix"}) == "PIX_PAGAMENTO_INSTANTANEO"
    assert ca.metodo_pagamento_ca({"group": "credit_card"}) == "CARTAO_CREDITO"
    assert ca.metodo_pagamento_ca({"group": "billing_note"}) == "BOLETO_BANCARIO"
    assert ca.metodo_pagamento_ca({"group": "outra"}) == "OUTRO"
    assert ca.metodo_pagamento_ca(None) is None


# --- receita ---------------------------------------------------------------------------------
def _criar(parcelas):
    return ca.criar_evento_financeiro(
        data_competencia=date(2026, 1, 15), valor=Decimal("94.80"), descricao="DESC [Ref: ESK-ORD-1]",
        desc_parcela="DESC", observacao="Eskolare 1-01", id_cliente="cli", conta_id="conta",
        categoria_id="cat", parcelas=parcelas, metodo="CARTAO_CREDITO",
        referencia="ESK-ORD-1",
    )


def test_criar_evento_um_post_com_n_parcelas(http):
    parcelas = ca.montar_parcelas(Decimal("94.80"), 3, Decimal("31.59"), date(2026, 1, 15))
    http["respostas"].append(httpx.Response(201, json={
        "id": "ev1", "condicao_pagamento": {"parcelas": [{"id": "p1"}, {"id": "p2"}, {"id": "p3"}]}}))

    assert _criar(parcelas) == ("ev1", ["p1", "p2", "p3"])
    (req,) = http["chamadas"]
    assert req.method == "POST" and req.url.path == "/v1/financeiro/contas-a-receber"
    assert req.headers["Authorization"] == "Bearer tok"
    body = json.loads(req.content)
    assert body["valor"] == 94.8 and body["referencia_externa"] == "ESK-ORD-1"
    assert body["rateio"] == [{"id_categoria": "cat", "valor": 94.8}]
    itens = body["condicao_pagamento"]["parcelas"]
    assert [i["descricao"] for i in itens] == ["Parcela 1/3 - DESC", "Parcela 2/3 - DESC", "Parcela 3/3 - DESC"]
    assert [i["detalhe_valor"]["valor_bruto"] for i in itens] == [31.59, 31.59, 31.62]
    assert [i["data_vencimento"] for i in itens] == ["2026-01-15", "2026-02-15", "2026-03-15"]
    assert {i["metodo_pagamento"] for i in itens} == {"CARTAO_CREDITO"}


def test_criar_evento_busca_parcelas_quando_resposta_incompleta(http):
    parcelas = ca.montar_parcelas(Decimal("94.80"), 2, Decimal("47.40"), date(2026, 1, 15))
    http["respostas"] += [
        httpx.Response(201, json={"id": "ev1"}),
        httpx.Response(200, json={"itens": [{"id": "p2", "data_vencimento": "2026-02-15"},
                                            {"id": "p1", "data_vencimento": "2026-01-15"}]}),
    ]
    assert _criar(parcelas) == ("ev1", ["p1", "p2"])
    assert http["chamadas"][1].url.path == "/v1/financeiro/eventos-financeiros/ev1/parcelas"


def test_criar_evento_sem_ids_levanta_resposta_incompleta(http):
    parcelas = ca.montar_parcelas(Decimal("10"), 1, None, date(2026, 1, 15))
    http["respostas"] += [httpx.Response(201, json={"id": "ev1"}), httpx.Response(200, json=[])]
    with pytest.raises(ca.RespostaIncompletaError) as exc:
        _criar(parcelas)
    assert exc.value.evento_id == "ev1"


def test_dry_run_nao_chama_api(http):
    parcelas = ca.montar_parcelas(Decimal("94.80"), 3, Decimal("31.59"), date(2026, 1, 15))
    with patch.object(ca, "dry_run", return_value=True):
        evento, ids = _criar(parcelas)
        baixa = ca.realizar_baixa(id_parcela="p1", data_pagamento=date(2026, 1, 15), valor=Decimal("1"),
                                  metodo="PIX_PAGAMENTO_INSTANTANEO", conta_id="conta", observacao="x")
        assert ca.buscar_baixa("p1") is None
    assert evento.startswith("DRYRUN-") and len(ids) == 3 and baixa.startswith("DRYRUN-")
    assert http["chamadas"] == []


# --- HTTP / retry ------------------------------------------------------------------------------
def test_request_401_renova_token_e_repete(http):
    http["respostas"] += [httpx.Response(401), httpx.Response(200, json={"itens": []})]
    with patch.object(ca, "_invalidar_cache_token") as invalidar:
        assert ca.buscar_baixa("p1") is None
    invalidar.assert_called_once()
    assert len(http["chamadas"]) == 2


def test_request_erro_persistente_grava_log(http):
    http["respostas"] += [httpx.Response(503)] * 4
    with pytest.raises(ca.ContaAzulApiError):
        ca.buscar_baixa("p1")
    assert len(http["chamadas"]) == 4          # 1 + 3 retries
    http["log_erro"].assert_called_once()


# --- baixa ---------------------------------------------------------------------------------------
def test_realizar_baixa(http):
    http["respostas"].append(httpx.Response(201, json={"id": "b1"}))
    r = ca.realizar_baixa(id_parcela="p1", data_pagamento=date(2026, 1, 15), valor=Decimal("31.62"),
                          metodo="CARTAO_CREDITO", conta_id="conta", observacao="Eskolare ORD-1 (Visa)")
    assert r == "b1"
    (req,) = http["chamadas"]
    assert req.method == "POST" and req.url.path == "/v1/financeiro/eventos-financeiros/parcelas/p1/baixa"
    body = json.loads(req.content)
    assert body["data_pagamento"] == "2026-01-15"
    assert body["composicao_valor"]["valor_bruto"] == 31.62
    assert body["metodo_pagamento"] == "CARTAO_CREDITO"


def test_buscar_baixa_existente(http):
    http["respostas"].append(httpx.Response(200, json=[{"id": "b9"}]))
    assert ca.buscar_baixa("p1") == "b9"
    assert http["chamadas"][0].url.path == "/v1/financeiro/eventos-financeiros/parcelas/p1/baixa"


def test_buscar_baixa_404_e_none(http):
    http["respostas"].append(httpx.Response(404))
    assert ca.buscar_baixa("p1") is None


# --- POST nunca é repetido às cegas ----------------------------------------------------------------
PARCELAS_1 = ca.montar_parcelas(Decimal("94.80"), 1, None, date(2026, 1, 15))


@pytest.mark.parametrize("falha", [httpx.Response(500), httpx.Response(502), httpx.Response(504), "timeout"])
def test_post_com_resultado_incerto_nao_repete(http, falha):
    def estourar(req):
        raise httpx.ReadTimeout("x", request=req)
    http["respostas"].append(estourar if falha == "timeout" else falha)
    with pytest.raises(ca.ResultadoIncertoError):
        _criar(PARCELAS_1)
    assert len(http["chamadas"]) == 1


def test_post_repete_quando_o_ca_nao_processou(http):
    def recusar(req):
        raise httpx.ConnectError("x", request=req)
    http["respostas"] += [httpx.Response(429, headers={"Retry-After": "7"}), recusar,
                          httpx.Response(201, json={"id": "ev", "condicao_pagamento": {"parcelas": [{"id": "p"}]}})]
    assert _criar(PARCELAS_1) == ("ev", ["p"])
    assert 7.0 in [c.args[0] for c in ca.time.sleep.call_args_list]


def test_ritmo_fica_abaixo_do_limite_do_ca():
    assert 1 / ca.INTERVALO_MIN < 10 and 60 / ca.INTERVALO_MIN <= 600


# --- recuperação ------------------------------------------------------------------------------------
def test_recuperar_confere_a_referencia_de_cada_candidata(http):
    http["respostas"] += [
        httpx.Response(200, json={"itens": [{"id": "x1"}, {"id": "y1"}]}),            # 2 payments do mesmo pedido
        httpx.Response(200, json={"evento": {"id": "evX", "codigo_referencia": "ESK-OUTRO"}}),
        httpx.Response(200, json={"evento": {"id": "evY", "codigo_referencia": "ESK-ORD-1"}}),
        httpx.Response(200, json=[{"id": "y2", "indice": 2}, {"id": "y1", "indice": 1}]),
    ]
    parcelas = ca.montar_parcelas(Decimal("10"), 2, None, date(2026, 1, 15))
    assert ca.recuperar_receita("ESK-ORD-1", "1-01", parcelas) == ("evY", ["y1", "y2"])
    busca = http["chamadas"][0].url.params
    assert busca["descricao"] == "1-01" and busca["data_vencimento_de"] == busca["data_vencimento_ate"] == "2026-01-15"
    assert "referencia_externa" not in busca           # o CA ignora este filtro


def test_recuperar_sem_correspondencia(http):
    http["respostas"] += [httpx.Response(200, json={"itens": [{"id": "x1"}]}),
                          httpx.Response(200, json={"evento": {"id": "evX", "codigo_referencia": "ESK-OUTRO"}})]
    assert ca.recuperar_receita("ESK-ORD-1", "1-01", PARCELAS_1) is None


def test_recuperar_com_numero_de_parcelas_errado_para(http):
    http["respostas"] += [httpx.Response(200, json={"itens": [{"id": "x1"}]}),
                          httpx.Response(200, json={"evento": {"id": "ev", "codigo_referencia": "ESK-ORD-1"}}),
                          httpx.Response(200, json=[{"id": "a"}, {"id": "b"}])]
    with pytest.raises(ca.RespostaIncompletaError):
        ca.recuperar_receita("ESK-ORD-1", "1-01", PARCELAS_1)


def test_baixa_sem_id_consulta_em_vez_de_inventar(http):
    kw = dict(id_parcela="p1", data_pagamento=date(2026, 1, 15), valor=Decimal("1"), metodo=None, conta_id="c", observacao="")
    http["respostas"] += [httpx.Response(200), httpx.Response(200, json=[{"id": "b7"}])]
    assert ca.realizar_baixa(**kw) == "b7"
    http["respostas"] += [httpx.Response(200), httpx.Response(200, json=[])]
    with pytest.raises(ca.ResultadoIncertoError):
        ca.realizar_baixa(**kw)
