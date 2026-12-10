"""Testes do orquestrador (sync.py) — sem banco real e sem Conta Azul real.

Cenário: order 100-01 com 2 payments (1x R$919 Pix + 6x R$600 cartão) e
order 200-01 sem payment autorizado (receita à vista, sem baixa).
"""
import copy
import inspect
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
import pytest

from app.services.conta_azul import receitas as ca
from app.services.conta_azul import sync
from app.services.conta_azul.auth import ContaAzulAuthError

DT = datetime(2026, 1, 15, 15, 0, tzinfo=timezone.utc)


def _order(uid, numero, total):
    return {"eskolare_uid": uid, "order_number": numero, "customer_name": "Ana Lima", "customer_cpf": None,
            "customer_email": "Ana@x.com ", "tentativas_envio": 0,
            "total": Decimal(total), "groups": [{"lines": [{"line_total": total, "product": {"title": "Material"}}]}],
            "date_authorized": DT, "date_created": DT, "status_envio": "PENDENTE_ENVIO", "conta_azul_parcelas": []}


ORDERS = [_order("o1", "100-01", "1519.00"), _order("o2", "200-01", "50.00")]
PAYMENTS = {"o1": [
    {"eskolare_uid": "p1", "order_uid": "o1", "code": "ORD-1", "amount": Decimal("919.00"), "installments": 1,
     "installment_amount": Decimal("919.00"), "payment_method": {"group": "pix", "name": "Pix"}, "date_paid": DT},
    {"eskolare_uid": "p2", "order_uid": "o1", "code": "ORD-2", "amount": Decimal("600.00"), "installments": 6,
     "installment_amount": Decimal("100.00"), "payment_method": {"group": "credit_card", "name": "Visa"},
     "date_paid": DT},
]}


PESSOA = {"id": "i1", "nome": "Ana Lima", "cpf": None, "emails": ["ana@x.com"], "chaves_nome": ["ANA LIMA"], "modo": "auto",
          "contato_uuid": None, "contato_nome": None, "completado": False}


def _settings(dry_run):
    return SimpleNamespace(env="development", dry_run=dry_run, data_corte=date(2020, 1, 1))


@pytest.fixture
def base():
    """Patches comuns aos dois modos."""
    engine = MagicMock()
    engine.connect.return_value.__enter__.return_value.execute.return_value.scalar.return_value = True
    with patch.object(sync, "engine", engine), \
         patch.object(sync, "_carregar_orders", side_effect=lambda corte: copy.deepcopy(ORDERS)), \
         patch.object(sync, "_payments_por_order", side_effect=lambda uids: copy.deepcopy(PAYMENTS)), \
         patch.object(sync, "obter_configuracao_atual", return_value={"conta_financeira": "conta", "categoria": "pad"}), \
         patch.object(sync.identidade, "carregar_para_envio", return_value={"ana@x.com": PESSOA}), \
         patch.object(sync.categorias, "carregar_mapa_categorias",
                      return_value={"uid": {}, "titulo": {"Material": "cat"}}):
        yield


@pytest.fixture
def real(base):
    """Modo real com 'banco' em memória e API do CA mockada no nível de receitas.py."""
    db: dict[str, list] = {"o1": [], "o2": []}
    marcas: list[tuple] = []

    def salvar(ctx, order_uid, entradas, descricao=None):
        db[str(order_uid)] = copy.deepcopy(entradas)

    def para_baixa(ctx, todos, orders):
        pend = {e["payment_uid"] for ents in db.values() for e in ents if not e["baixa_id"]}
        return [{**p, "order_number": orders[p["order_uid"]]["order_number"], "status_envio": "PENDENTE_ENVIO"}
                for p in todos if p["eskolare_uid"] in pend]

    def criar(**kw):
        codigo = kw["descricao"].rsplit("ESK-", 1)[1].rstrip("]")
        return f"ev-{codigo}", [f"{codigo}-p{p['numero']}" for p in kw["parcelas"]]

    with patch.object(sync, "get_settings", return_value=_settings(False)), \
         patch.object(sync, "_get_valid_access_token"), \
         patch.object(sync, "_recuperar_enviando") as recuperar, \
         patch.object(sync, "SessionLocal"), \
         patch.object(sync, "_marcar", side_effect=lambda ctx, ent, uid, st, msg=None, delta_tentativas=0:
                      marcas.append((ent, uid, st, delta_tentativas))), \
         patch.object(sync, "_salvar_parcelas", side_effect=salvar), \
         patch.object(sync, "_ler_parcelas", side_effect=lambda ctx, uid: copy.deepcopy(db[str(uid)])), \
         patch.object(sync, "_payments_para_baixa", side_effect=para_baixa), \
         patch.object(sync, "_exigir_mesmo_ambiente") as ambiente, \
         patch.object(sync.contatos, "resolver", return_value="cli"), \
         patch.object(ca, "criar_evento_financeiro", side_effect=criar) as criar_mock, \
         patch.object(ca, "buscar_baixa", return_value=None) as buscar, \
         patch.object(ca, "realizar_baixa", side_effect=lambda **kw: f"b-{kw['id_parcela']}") as baixar:
        yield {"db": db, "marcas": marcas, "criar": criar_mock, "buscar": buscar, "baixar": baixar,
               "recuperar": recuperar, "ambiente": ambiente}


def test_fluxo_completo_receitas_por_payment_e_baixas(real):
    eventos = list(sync._sync_eventos())
    assert [e["status"] for e in eventos] == ["starting", "started", "progress", "progress", "started", "progress", "progress", "done"]
    assert [e.get("fase") for e in eventos if e["status"] == "started"] == ["receitas", "baixas"]
    done = eventos[-1]
    assert done["receitas"] == 3            # ORD-1, ORD-2 e a order sem payment
    assert done["baixas"] == 1 + 6
    assert done["erros"] == 0 and done["dry_run"] is False

    o1 = real["db"]["o1"]
    assert len(o1) == 7 and all(e["baixa_id"] for e in o1)
    assert [e["valor"] for e in o1 if e["payment_code"] == "ORD-2"] == ["100.00"] * 6
    assert {e["vencimento"] for e in o1 if e["payment_code"] == "ORD-2"} == {
        "2026-01-15", "2026-02-15", "2026-03-15", "2026-04-15", "2026-05-15", "2026-06-15"}
    o2 = real["db"]["o2"]
    assert len(o2) == 1 and o2[0]["payment_uid"] is None and o2[0]["baixa_id"] is None
    assert ("order", "o1", "ENVIADO", 0) in real["marcas"]
    assert ("payment", "p2", "ENVIADO", 0) in real["marcas"]
    real["recuperar"].assert_called_once()


def test_falha_no_segundo_payment_preserva_o_primeiro(real):
    original = real["criar"].side_effect

    def falha_ord2(**kw):
        if "ESK-ORD-2" in kw["descricao"]:
            raise ca.ContaAzulApiError(400, "rateio inválido", "criar_evento_financeiro")
        return original(**kw)

    real["criar"].side_effect = falha_ord2
    done = list(sync._sync_eventos())[-1]
    assert done["erros"] == 1 and done["aguardando"] == 2
    assert [e["payment_code"] for e in real["db"]["o1"]] == ["ORD-1"]   # 1º payment salvo
    assert ("order", "o1", "ERRO", 0) in real["marcas"]
    assert done["baixas"] == 1                                          # só a parcela do ORD-1


def test_retry_cria_so_os_payments_que_faltam(real):
    ORDERS_PARCIAL = copy.deepcopy(ORDERS)
    ORDERS_PARCIAL[0]["conta_azul_parcelas"] = [{"payment_uid": "p1", "payment_code": "ORD-1", "evento_id": "ev",
                                                 "parcela_id": "x", "numero": 1, "total_parcelas": 1,
                                                 "vencimento": "2026-01-15", "valor": "919.00", "baixa_id": "b"}]
    with patch.object(sync, "_carregar_orders", return_value=ORDERS_PARCIAL):
        list(sync._sync_eventos())
    codigos = [c.kwargs["descricao"].rsplit("ESK-", 1)[1] for c in real["criar"].call_args_list]
    assert codigos == ["ORD-2]", "200-01]"]


def test_baixa_existente_no_ca_nao_e_duplicada(real):
    real["buscar"].side_effect = lambda pid: "b-ja-existe" if pid == "ORD-1-p1" else None
    pags = copy.deepcopy(PAYMENTS)
    for p in pags["o1"]:
        p["tentativas_envio"] = 1                       # já houve tentativa: consulta antes
    with patch.object(sync, "_payments_por_order", return_value=pags):
        list(sync._sync_eventos())
    baixadas = [c.kwargs["id_parcela"] for c in real["baixar"].call_args_list]
    assert "ORD-1-p1" not in baixadas and len(baixadas) == 6
    assert next(e for e in real["db"]["o1"] if e["parcela_id"] == "ORD-1-p1")["baixa_id"] == "b-ja-existe"


def test_auth_error_aborta_sem_marcar_erro(real):
    real["criar"].side_effect = ContaAzulAuthError("refresh recusado")
    with pytest.raises(ContaAzulAuthError):
        list(sync._sync_eventos())
    assert ("order", "o1", "PENDENTE_ENVIO", -1) in real["marcas"]       # volta ao estado anterior
    assert not any(m[2] == "ERRO" for m in real["marcas"])


def test_stream_converte_falha_em_evento_error(real):
    real["criar"].side_effect = ContaAzulAuthError("refresh recusado")
    ultimo = list(sync.sync_conta_azul_stream())[-1]
    assert '"status": "error"' in ultimo and "Reconecte o Conta Azul" in ultimo


def test_dry_run_nao_chama_api_nem_grava(base):
    """DRY_RUN usa as funções reais de receitas.py: 0 HTTP e 0 escrita no banco."""
    def proibido(req):
        raise AssertionError(f"HTTP no DRY_RUN: {req.url}")

    sessao_ca = MagicMock()
    sessao_ca.__enter__.return_value.execute.return_value.first.return_value = None   # contato fora do cache
    antigo, ca._HTTP = ca._HTTP, httpx.Client(transport=httpx.MockTransport(proibido))
    try:
        with patch.object(sync, "get_settings", return_value=_settings(True)), \
             patch.object(ca, "get_settings", return_value=_settings(True)), \
             patch.object(sync, "_get_valid_access_token") as token, \
             patch.object(sync, "_recuperar_enviando") as recuperar, \
             patch.object(sync, "SessionLocal") as sessao_sync, \
             patch.object(ca, "SessionLocal", return_value=sessao_ca):
            done = sync.sync_conta_azul()
    finally:
        ca._HTTP = antigo
    assert done["dry_run"] is True and done["receitas"] == 3 and done["baixas"] == 7 and done["erros"] == 0
    sessao_sync.assert_not_called()           # nenhum UPDATE em eskolare_*
    token.assert_not_called()
    recuperar.assert_not_called()
    sessao_ca.__enter__.return_value.commit.assert_not_called()   # cache de contato não é gravado


def test_categoria_vem_do_mapeamento_de_produtos(real):
    done = list(sync._sync_eventos())[-1]
    assert {c.kwargs["categoria_id"] for c in real["criar"].call_args_list} == {"cat"}
    assert done["sem_mapeamento"] == 0


def test_produto_nao_mapeado_usa_categoria_padrao(real):
    with patch.object(sync.categorias, "carregar_mapa_categorias", return_value={"uid": {}, "titulo": {}}):
        done = list(sync._sync_eventos())[-1]
    assert {c.kwargs["categoria_id"] for c in real["criar"].call_args_list} == {"pad"}
    assert done["sem_mapeamento"] == 2


# --- identidade ----------------------------------------------------------------------------
def test_sem_identidade_confirmada_nada_e_enviado(real):
    with patch.object(sync.identidade, "carregar_para_envio", return_value={}):
        done = list(sync._sync_eventos())[-1]
    assert done["receitas"] == 0 and done["erros"] == 0 and done["aguardando_identidade"] == 2
    real["criar"].assert_not_called()
    assert real["marcas"] == []                         # não vira erro nem gasta tentativa


def test_pedidos_da_mesma_pessoa_usam_o_mesmo_contato(real):
    orders = copy.deepcopy(ORDERS)
    orders[1]["customer_email"] = "outro@x.com"          # 2º e-mail da mesma identidade
    with patch.object(sync, "_carregar_orders", return_value=orders), \
         patch.object(sync.identidade, "carregar_para_envio", return_value={"ana@x.com": PESSOA, "outro@x.com": PESSOA}):
        list(sync._sync_eventos())
    assert {c.kwargs["id_cliente"] for c in real["criar"].call_args_list} == {"cli"}
    sync.contatos.resolver.assert_called_once()


def test_contato_duvidoso_para_o_pedido_sem_gastar_tentativa(real):
    with patch.object(sync.contatos, "resolver", side_effect=sync.contatos.RevisarIdentidadeError("Revise")):
        done = list(sync._sync_eventos())[-1]
    assert done["receitas"] == 0 and done["erros"] == 2
    assert ("order", "o1", "ERRO", -1) in real["marcas"]


def test_bulk_informa_identidade_pendente(real):
    with patch.object(sync.identidade, "carregar_para_envio", return_value={}):
        done = _bulk(["p1"])
    assert done["receitas"] == 0
    assert done["pulados"] == [{"code": "ORD-1", "motivo": "identidade do cliente não confirmada"}]


# --- nova tentativa não duplica -------------------------------------------------------------------
def test_nova_tentativa_recupera_receita_ja_criada(real):
    orders = copy.deepcopy(ORDERS[:1])
    orders[0] |= {"status_envio": "ERRO", "tentativas_envio": 1}
    with patch.object(sync, "_carregar_orders", return_value=orders), \
         patch.object(ca, "recuperar_receita", side_effect=lambda ref, *_: ("ev-velho", ["velha"]) if ref == "ESK-ORD-1" else None):
        list(sync._sync_eventos())
    assert [c.kwargs["referencia"] for c in real["criar"].call_args_list] == ["ESK-ORD-2"]
    assert real["db"]["o1"][0]["parcela_id"] == "velha"


def test_primeira_tentativa_nao_consulta(real):
    with patch.object(ca, "recuperar_receita") as recuperar:
        list(sync._sync_eventos())
    recuperar.assert_not_called()
    real["buscar"].assert_not_called()


# --- trava de ambiente ------------------------------------------------------------------------------
def test_envios_de_outra_conta_bloqueiam_o_sync(real):
    real["ambiente"].side_effect = sync.AmbienteDivergenteError("rode a virada")
    ultimo = list(sync.sync_conta_azul_stream())[-1]
    assert "rode a virada" in ultimo
    real["criar"].assert_not_called()


def test_exigir_mesmo_ambiente():
    with patch.object(sync, "SessionLocal") as sl:
        scalar = sl.return_value.__enter__.return_value.execute.return_value.scalar
        scalar.return_value = None
        sync._exigir_mesmo_ambiente("production")
        scalar.return_value = "development"
        with pytest.raises(sync.AmbienteDivergenteError, match="teste"):
            sync._exigir_mesmo_ambiente("production")


def test_marcar_grava_o_ambiente():
    ctx = sync._Ctx(dry_run=False, ambiente="development", conta_id="c", categoria_padrao=None)
    with patch.object(sync, "SessionLocal") as sl:
        sync._marcar(ctx, "order", "o1", "ENVIADO")
    sql, params = sl.return_value.__enter__.return_value.execute.call_args.args
    assert "conta_azul_ambiente = :amb" in str(sql) and params["amb"] == "development"


# --- envio manual (bulk) -------------------------------------------------------------------
def _linha(uid="p1", **kw):
    return {"eskolare_uid": uid, "code": f"C-{uid}", "status": "authorized", "status_envio": "PENDENTE_ENVIO",
            "order_uid": "o1", "order_status": "invoiced", "order_envio": "PENDENTE_ENVIO", "no_corte": True, **kw}


def _bulk(uids, payments=PAYMENTS, orders=None, pulados=()):
    """Roda o envio manual com a classificação já resolvida."""
    with patch.object(sync, "_classificar_selecionados", return_value=([_linha(u) for u in uids], list(pulados))), \
         patch.object(sync, "_carregar_orders_por_uid", return_value=copy.deepcopy(orders or ORDERS[:1])), \
         patch.object(sync, "_carregar_orders", side_effect=AssertionError("bulk não carrega tudo")), \
         patch.object(sync, "_payments_por_order", return_value=copy.deepcopy(payments)):
        return list(sync._sync_eventos(uids))[-1]


def test_bulk_envia_so_o_selecionado_e_mantem_a_order_aberta(real):
    done = _bulk(["p1"], pulados=[{"code": "X", "motivo": "ignorado"}])
    assert done["receitas"] == 1 and done["baixas"] == 1
    assert done["pulados"] == [{"code": "X", "motivo": "ignorado"}]
    assert {e["payment_uid"] for e in real["db"]["o1"]} == {"p1"}
    assert real["marcas"][1] == ("order", "o1", "PENDENTE_ENVIO", -1)     # p2 continua disponível
    assert ("order", "o1", "ENVIADO", 0) not in real["marcas"]
    assert ("payment", "p1", "ENVIADO", 0) in real["marcas"]


def test_bulk_com_todos_os_payments_fecha_a_order(real):
    assert _bulk(["p1", "p2"])["receitas"] == 2
    assert ("order", "o1", "ENVIADO", 0) in real["marcas"]


def test_bulk_com_o_outro_payment_ignorado_fecha_a_order(real):
    pags = copy.deepcopy(PAYMENTS)
    pags["o1"][1]["status_envio"] = "IGNORADO"
    _bulk(["p1"], payments=pags)
    assert ("order", "o1", "ENVIADO", 0) in real["marcas"]


def test_bulk_nao_recria_receita_existente(real):
    orders = copy.deepcopy(ORDERS[:1])
    orders[0]["conta_azul_parcelas"] = [{"payment_uid": "p1", "baixa_id": None}]
    assert _bulk(["p1"], orders=orders)["receitas"] == 0
    real["criar"].assert_not_called()
    assert not any(m[0] == "order" for m in real["marcas"])


def test_bulk_dry_run_nao_grava(base):
    with patch.object(sync, "get_settings", return_value=_settings(True)), \
         patch.object(ca, "get_settings", return_value=_settings(True)), \
         patch.object(ca, "_request", side_effect=AssertionError("HTTP no DRY_RUN")), \
         patch.object(sync, "SessionLocal") as sessao:
        done = _bulk(["p2"])
    assert done["dry_run"] and done["receitas"] == 1 and done["baixas"] == 6
    sessao.assert_not_called()


@pytest.mark.parametrize("campos,trecho", [
    ({}, None),
    ({"status_envio": "ERRO"}, None),                       # re-tenta, sem limite de tentativas
    ({"status_envio": "IGNORADO"}, "ignorado"),
    ({"status_envio": "ENVIADO"}, "já enviado"),
    ({"status": "waiting"}, "não autorizado"),
    ({"order_uid": None, "order_status": None}, "não sincronizado"),
    ({"order_status": "canceled"}, "não faturado"),
    ({"no_corte": False}, "data de corte"),
    ({"order_envio": "VERIFICAR_MANUAL"}, "verificação manual"),
])
def test_motivo_pulado(campos, trecho):
    motivo = sync._motivo_pulado(_linha(**campos))
    assert motivo is None if trecho is None else trecho in motivo


def test_classificar_informa_uid_inexistente():
    with patch.object(sync, "SessionLocal") as sl:
        sl.return_value.__enter__.return_value.execute.return_value.mappings.return_value = [
            _linha("p1"), _linha("p2", status="waiting")]
        aptos, pulados = sync._classificar_selecionados(["p1", "p2", "p9"], date(2020, 1, 1))
    assert [a["eskolare_uid"] for a in aptos] == ["p1"]
    assert pulados == [{"code": "C-p2", "motivo": "pagamento não autorizado"}, {"code": "p9", "motivo": "não encontrado"}]


# --- ignorados --------------------------------------------------------------------------------
def test_order_com_todos_os_payments_ignorados_nao_gera_receita(real):
    """Não pode cair na regra 'order sem payment', que criaria uma receita com o total."""
    pags = copy.deepcopy(PAYMENTS)
    for p in pags["o1"]:
        p["status_envio"] = "IGNORADO"
    with patch.object(sync, "_payments_por_order", return_value=pags):
        done = list(sync._sync_eventos())[-1]
    assert done["receitas"] == 1 and real["db"]["o1"] == []          # só a 200-01
    assert not any(m[1] == "o1" for m in real["marcas"])


def test_payment_ignorado_fica_fora_do_sync_geral(real):
    pags = copy.deepcopy(PAYMENTS)
    pags["o1"][1]["status_envio"] = "IGNORADO"
    with patch.object(sync, "_payments_por_order", return_value=pags):
        list(sync._sync_eventos())
    assert {e["payment_uid"] for e in real["db"]["o1"]} == {"p1"}


def _sessao_acao(sl, lock=True, status="PENDENTE_ENVIO", rowcount=1):
    s = sl.return_value.__enter__.return_value
    s.execute.return_value.scalar.return_value = lock
    s.execute.return_value.first.return_value = SimpleNamespace(status_envio=status) if status else None
    s.execute.return_value.rowcount = rowcount
    return s


@pytest.mark.parametrize("acao", [sync.ignorar_payment, sync.restaurar_payment])
def test_ignorar_e_restaurar_esperam_o_sync_terminar(acao):
    with patch.object(sync, "SessionLocal") as sl:
        s = _sessao_acao(sl, lock=False)
        with pytest.raises(sync.SyncEmAndamentoError):
            acao("u")
    s.commit.assert_not_called()


def test_ignorar_grava_e_recusa_o_que_ja_foi_enviado():
    with patch.object(sync, "SessionLocal") as sl:
        s = _sessao_acao(sl)
        sync.ignorar_payment("u")
        s.commit.assert_called_once()
    with patch.object(sync, "SessionLocal") as sl:
        s = _sessao_acao(sl, status="ENVIADO", rowcount=0)
        with pytest.raises(sync.AcaoInvalidaError):
            sync.ignorar_payment("u")
        s.commit.assert_not_called()
    with patch.object(sync, "SessionLocal") as sl:
        _sessao_acao(sl, status=None)
        with pytest.raises(sync.PagamentoNaoEncontradoError):
            sync.ignorar_payment("u")


def test_restaurar_reabre_a_order():
    with patch.object(sync, "SessionLocal") as sl:
        s = _sessao_acao(sl, status="IGNORADO")
        sync.restaurar_payment("u")
    sqls = " ".join(str(c.args[0]) for c in s.execute.call_args_list)
    assert "UPDATE public.eskolare_orders" in sqls and "UPDATE public.eskolare_payments" in sqls
    s.commit.assert_called_once()
    with patch.object(sync, "SessionLocal") as sl:
        _sessao_acao(sl, status="PENDENTE_ENVIO")
        with pytest.raises(sync.AcaoInvalidaError):
            sync.restaurar_payment("u")


def test_fluxo_nao_toca_tabelas_do_sophia():
    pasta = Path(inspect.getfile(sync)).parent
    for nome in ("sync.py", "receitas.py", "auth.py", "categorias.py", "configuracoes.py", "contatos.py"):
        codigo = (pasta / nome).read_text(encoding="utf-8")
        assert "payment_match" not in codigo and "sophia_lancamento" not in codigo, nome
    for nome in ("sync.py", "receitas.py", "categorias.py"):   # categoria não vem mais do mapeamento do Sophia
        assert "mapeamento_categorias" not in (pasta / nome).read_text(encoding="utf-8"), nome
