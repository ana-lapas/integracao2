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
         patch.object(ca, "obter_ou_criar_contato", return_value="cli"), \
         patch.object(ca, "criar_evento_financeiro", side_effect=criar) as criar_mock, \
         patch.object(ca, "buscar_baixa", return_value=None) as buscar, \
         patch.object(ca, "realizar_baixa", side_effect=lambda **kw: f"b-{kw['id_parcela']}") as baixar:
        yield {"db": db, "marcas": marcas, "criar": criar_mock, "buscar": buscar, "baixar": baixar,
               "recuperar": recuperar}


def test_fluxo_completo_receitas_por_payment_e_baixas(real):
    eventos = list(sync._sync_eventos())
    assert [e["status"] for e in eventos] == ["starting", "started", "progress", "started", "progress", "done"]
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


def test_fluxo_nao_toca_tabelas_do_sophia():
    pasta = Path(inspect.getfile(sync)).parent
    for nome in ("sync.py", "receitas.py", "auth.py", "categorias.py", "configuracoes.py"):
        codigo = (pasta / nome).read_text(encoding="utf-8")
        assert "payment_match" not in codigo and "sophia_lancamento" not in codigo, nome
    for nome in ("sync.py", "receitas.py", "categorias.py"):   # categoria não vem mais do mapeamento do Sophia
        assert "mapeamento_categorias" not in (pasta / nome).read_text(encoding="utf-8"), nome
