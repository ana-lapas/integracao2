"""Etapas do cron: cada uma chama a função que já existe; elegibilidade e idempotência (spec §4, §6, §10)."""
from unittest.mock import MagicMock, patch

import pytest

from app.cron import conciliacao as cron
from app.services.baixas import fila, regras
from app.services.conta_azul import sync as envio

NUNCA = lambda: False   # noqa: E731  (parar(): o prazo nunca acaba)


# --- 1-4: os geradores dos syncs, os mesmos das rotas SSE ------------------------------------------
@pytest.mark.parametrize("funcao,modulo", [
    (cron._sync_customers, "app.integrations.eskolare.customer_sync"),
    (cron._sync_orders, "app.integrations.eskolare.order_sync"),
    (cron._sync_payments, "app.integrations.eskolare.payment_sync"),
    (cron._sync_transactions, "app.integrations.eskolare.transactions"),
])
def test_syncs_usam_o_gerador_da_rota(funcao, modulo):
    with patch(f"{modulo}._sync_eventos", return_value=iter([{"status": "done", "total": 5}])) as gerador:
        assert cron._consumir(funcao(cron.Execucao(), NUNCA), NUNCA) == {"status": "done", "total": 5}
    gerador.assert_called_once_with()


# --- 5: o mesmo envio do botão ------------------------------------------------------------------------
def test_envio_sem_filtro_e_o_envio_de_todos_os_elegiveis():
    with patch.object(envio, "_sync_eventos", return_value=iter([])) as enviar:
        cron._enviar_pagamentos(cron.Execucao(), NUNCA)
    enviar.assert_called_once_with()   # = sync_conta_azul(): RN-01, identidade, RN-10, RN-13


def test_envio_com_filtro_usa_o_caminho_do_botao():
    ex = cron.Execucao(desde=cron.date(2025, 12, 10), somente_sacados=True)
    with patch.object(cron, "pagamentos_desde", return_value=["u1", "u2"]) as desde, \
         patch.object(envio, "_sync_eventos", return_value=iter([])) as enviar:
        cron._enviar_pagamentos(ex, NUNCA)
    desde.assert_called_once_with(cron.date(2025, 12, 10), True)
    enviar.assert_called_once_with(payment_uids=["u1", "u2"])   # revalida com _motivo_pulado, devolve os pulados


def test_envio_com_filtro_sem_candidatos_nao_chama_o_ca():
    with patch.object(cron, "pagamentos_desde", return_value=[]), patch.object(envio, "_sync_eventos") as enviar:
        final = cron._consumir(cron._enviar_pagamentos(cron.Execucao(desde=cron.date(2025, 12, 10)), NUNCA), NUNCA)
    assert final["total"] == 0 and not enviar.called


@pytest.mark.parametrize("sacados,tem_exists", [(True, True), (False, False)])
def test_pagamentos_desde_filtra_sacados(sacados, tem_exists):
    with patch.object(cron, "SessionLocal") as sessao:
        s = sessao.return_value.__enter__.return_value
        s.execute.return_value.scalars.return_value.all.return_value = ["u1"]
        assert cron.pagamentos_desde(cron.date(2025, 12, 10), sacados) == ["u1"]
        sql = str(s.execute.call_args.args[0])
    assert "p.status = 'authorized'" in sql and ("EXISTS" in sql) is tem_exists


def test_envio_manual_em_andamento_vira_erro_da_etapa():
    def ocupado(*_a, **_k):
        raise envio.SyncEmAndamentoError("Já existe uma sincronização do Conta Azul em andamento.")
        yield   # gerador, como o real
    ex = cron.Execucao()
    ex.comecar()
    with patch.object(envio, "_sync_eventos", side_effect=ocupado):
        r = cron._rodar_etapa(ex, cron.ETAPAS[4])
    assert r["status"] == "ERRO" and "em andamento" in r["error"]


# Elegibilidade do envio = sync._motivo_pulado (a MESMA regra da tela e do botão)
BASE = {"status": "authorized", "status_envio": "PENDENTE_ENVIO", "order_uid": "o", "order_status": "delivered",
        "order_envio": "PENDENTE_ENVIO", "no_corte": True}


@pytest.mark.parametrize("ajuste,motivo", [
    ({}, None),
    ({"order_uid": None, "order_status": None}, "pedido ainda não sincronizado"),
    ({"status_envio": "ENVIADO"}, "já enviado"),                       # 2ª execução: não reenvia (RN-10)
    ({"status_envio": "IGNORADO"}, "ignorado"),
    ({"status": "cancelled"}, "pagamento não autorizado"),
    ({"order_status": "pending"}, "pedido não faturado nem entregue"),
    ({"no_corte": False}, "pedido anterior à data de corte"),
])
def test_elegibilidade_do_envio(ajuste, motivo):
    assert envio._motivo_pulado(BASE | ajuste) == motivo


def test_segunda_execucao_nao_reenvia_os_ja_enviados():
    """Os mesmos uids de novo: todos viram `pulados` ("já enviado"), nada vai ao CA."""
    linhas = [{**BASE, "eskolare_uid": "u1", "code": "ORD-1", "status_envio": "ENVIADO"},
              {**BASE, "eskolare_uid": "u2", "code": "ORD-2", "status_envio": "ENVIADO"}]
    with patch.object(envio, "SessionLocal") as sessao:
        sessao.return_value.__enter__.return_value.execute.return_value.mappings.return_value = linhas
        aptos, pulados = envio._classificar_selecionados(["u1", "u2"], cron.date(2020, 1, 1))
    assert aptos == [] and [p["motivo"] for p in pulados] == ["já enviado", "já enviado"]


# --- 6: baixas ---------------------------------------------------------------------------------------
def test_enfileirar_baixas_reenfileira_transitorios_e_reavalia():
    with patch.object(fila, "schema_pronto", return_value=True), \
         patch.object(fila, "reenfileirar_transitorios", return_value=2), \
         patch.object(fila, "reavaliar", return_value={"baixas_na_fila": 3, "baixas_verificar": 0}):
        assert cron._enfileirar_baixas(cron.Execucao(), NUNCA) == {"reenfileiradas": 2, "baixas_na_fila": 3, "baixas_verificar": 0}


def test_enfileirar_baixas_sem_schema_falha_a_etapa():
    with patch.object(fila, "schema_pronto", return_value=False), pytest.raises(fila.SchemaDesatualizadoError):
        cron._enfileirar_baixas(cron.Execucao(), NUNCA)


PARCELAS_CA = [{"payment_uid": "p", "numero": 1, "parcela_id": "par-1"}]


def _decidir(status: str, envio_atual: str = "PENDENTE_ENVIO", baixa: str | None = None):
    return regras.evaluate_transition({"batch_status": status, "tem_chargeback": False}, baixa_id=baixa,
                                      status_atual=envio_atual, payment_status="authorized", payment_envio="ENVIADO",
                                      parcelas_ca=PARCELAS_CA, payment_uid="p", installment=1)


def test_elegibilidade_da_baixa():
    assert _decidir("WITHDRAWN").enfileirar and _decidir("COMPLETED").enfileirar   # sacada + parcela + sem baixa
    assert not _decidir("PENDING").enfileirar and not _decidir("AVAILABLE").enfileirar   # RN-02: ainda na Eskolare
    assert _decidir("WITHDRAWN", baixa="bx").status_envio == "ENVIADO"               # já tem baixa
    assert _decidir("WITHDRAWN", envio_atual="ERRO") is None                         # ERRO: só volta por decisão


@pytest.mark.parametrize("msg,volta", [
    ('Erro no Conta Azul (criar_baixa, HTTP 404): {"error":"Parcela não encontrada"}', False),   # apagada: manual
    ("Erro no Conta Azul (criar_baixa, HTTP 400): payload", False),
    ("Erro no Conta Azul (criar_baixa, HTTP 503): indisponível", True),
    ("Erro no Conta Azul (criar_baixa, HTTP 429): limite", True),
    ("ReadTimeout: timed out", True),
    ("Resultado incerto: o POST pode ter gravado", True),
    ("algo estranho", False), (None, False),
])
def test_erro_transitorio(msg, volta):
    assert regras.erro_transitorio(msg) is volta


def test_reenfileirar_transitorios_nunca_devolve_404():
    falhas = [{"id": 1, "batch_id": 10, "ultimo_erro": "Erro no Conta Azul (criar_baixa, HTTP 503): x"},
              {"id": 2, "batch_id": 20, "ultimo_erro": 'Erro no Conta Azul (criar_baixa, HTTP 404): {"error":"Parcela não encontrada"}'},
              {"id": 3, "batch_id": 30, "ultimo_erro": "ConnectTimeout"}]
    with patch.object(fila, "SessionLocal") as sessao, patch.object(fila.conciliacao_eskolare, "limpar_cache"):
        s = sessao.return_value.__enter__.return_value
        s.execute.return_value.mappings.return_value.all.return_value = falhas
        assert fila.reenfileirar_transitorios() == 2
        jobs, batches = s.execute.call_args_list[1].args[1], s.execute.call_args_list[2].args[1]
    assert jobs == {"ids": [1, 3]} and batches == {"ids": [10, 30]}


def test_reavaliar_duas_vezes_nao_duplica_jobs():
    """dedup_key única + ON CONFLICT DO NOTHING: a 2ª rodada não cria job (spec §4)."""
    linha = {"id": 7, "batch_uid": "b", "installment": 1, "batch_number": "SPL-1", "payment_uid": "p",
             "batch_status": "WITHDRAWN", "tem_chargeback": False, "conta_azul_baixa_id": None, "conta_azul_ambiente": None,
             "status_envio": "PENDENTE_ENVIO", "payment_status": "authorized", "payment_envio": "ENVIADO",
             "conta_azul_parcelas": PARCELAS_CA}
    chaves: set = set()

    def execute(sql, params=None):
        r = MagicMock()
        r.mappings.return_value.all.return_value = [linha]
        if "INSERT INTO public.outbox_jobs" in str(sql):
            assert "ON CONFLICT (dedup_key) DO NOTHING" in str(sql)
            r.rowcount = 0 if params["k"] in chaves else 1
            chaves.add(params["k"])
        return r
    with patch.object(fila, "SessionLocal") as sessao, patch.object(fila.conciliacao_eskolare, "limpar_cache"), \
         patch.object(fila, "get_settings", return_value=MagicMock(env="development")):
        sessao.return_value.__enter__.return_value.execute.side_effect = execute
        assert fila.reavaliar()["baixas_na_fila"] == 1
        assert fila.reavaliar()["baixas_na_fila"] == 0
    assert chaves == {"baixa:development:SPL-1:1"}   # 1 por PARCELA (batch = pagamento inteiro)


# --- 7: drenar a fila ---------------------------------------------------------------------------------
@pytest.fixture
def ca_real(monkeypatch):
    monkeypatch.delenv("WORKER_MODE", raising=False)
    with patch("app.services.conta_azul.settings.get_settings", return_value=MagicMock(dry_run=False)):
        yield


def test_drenar_ate_esvaziar(ca_real):
    with patch("app.services.baixas.worker.processar_fila", side_effect=[{"feita": 2}, {"feita": 1, "reagendado": 1}, {}]) as p:
        assert cron._drenar_outbox(cron.Execucao(), NUNCA) == {"feita": 3, "reagendado": 1}
    assert p.call_count == 3 and p.call_args.kwargs == {"limite": cron.DRENAR_LOTE}


def test_drenar_para_no_prazo(ca_real):
    with patch("app.services.baixas.worker.processar_fila", return_value={"feita": 1}), pytest.raises(cron.PrazoEstourado):
        cron._drenar_outbox(cron.Execucao(), lambda: True)


def test_drenar_sem_conta_configurada(ca_real):
    with patch("app.services.baixas.worker.processar_fila", return_value={"erro": "Conta financeira padrão não configurada."}):
        assert cron._drenar_outbox(cron.Execucao(), NUNCA) == {"erro": "Conta financeira padrão não configurada."}


def test_drenar_pulado_com_worker_continuo(monkeypatch):
    monkeypatch.setenv("WORKER_MODE", "continuous")
    with patch("app.services.baixas.worker.processar_fila") as p:
        assert cron._drenar_outbox(cron.Execucao(), NUNCA) == {"skipped": "worker contínuo"}
    p.assert_not_called()


def test_drenar_pulado_em_simulacao(monkeypatch):
    monkeypatch.delenv("WORKER_MODE", raising=False)
    with patch("app.services.conta_azul.settings.get_settings", return_value=MagicMock(dry_run=True)), \
         patch("app.services.baixas.worker.processar_fila") as p:
        assert "simulação" in cron._drenar_outbox(cron.Execucao(), NUNCA)["skipped"]
    p.assert_not_called()
