"""Orquestrador do cron: kill switch, lock, órfãos, pipeline, falha parcial, prazo e banco fora (spec §2, §5, §7, §10)."""
from unittest.mock import patch

import pytest
from sqlalchemy.exc import OperationalError

from app.cron import conciliacao as cron

from .conftest import etapa

NOMES = ("sync_customers", "sync_orders", "sync_payments", "sync_transactions",
         "enviar_pagamentos", "enfileirar_baixas", "drenar_outbox")


def _sete(chamadas: list, **especiais) -> tuple:
    return tuple(especiais.get(n) or etapa(n, {"total": 1}, chamadas=chamadas) for n in NOMES)


def test_kill_switch_sai_sem_tocar_no_banco(monkeypatch):
    monkeypatch.setenv("CRON_ENABLED", "false")
    with patch.object(cron.engine, "connect") as connect:
        assert cron.executar() == 0
    connect.assert_not_called()


def test_lock_ocupado_sai_com_0_sem_executar(conexao):
    """2º processo: o 1º tem o lock → este sai sem registrar run nem rodar etapa."""
    conexao.lock = False
    chamadas: list = []
    assert cron.executar(etapas=_sete(chamadas)) == 0
    assert chamadas == [] and conexao.triggered_by is None and conexao.fechada


def test_orfaos_e_retencao(conexao):
    conexao.orfaos = 1
    cron.executar(etapas=())
    limpeza = " ".join(q for q, _ in conexao.sqls[:4])
    assert "status = 'RUNNING'" in limpeza and "INTERVAL '35 minutes'" in limpeza and "SET status = 'FAILED'" in limpeza
    assert "DELETE FROM public.cron_runs" in limpeza and "INTERVAL '90 days'" in limpeza


def test_pipeline_feliz_grava_as_7_etapas_e_solta_o_lock(conexao):
    chamadas: list = []
    assert cron.executar(etapas=_sete(chamadas)) == 0
    assert chamadas == list(NOMES)
    assert [s["step"] for s in conexao.steps] == list(NOMES)
    assert all(s["status"] == "OK" and s["counts"] == {"total": 1} and "duration_ms" in s for s in conexao.steps)
    assert conexao.final["st"] == "OK" and conexao.final["e"] is None and conexao.final["m"] is not None
    assert conexao.triggered_by == "cron" and conexao.unlock and conexao.fechada


def test_etapa_4_falha_vira_partial_e_5_6_7_rodam(conexao):
    chamadas: list = []
    falha = etapa("sync_transactions", erro=RuntimeError("Eskolare fora"), chamadas=chamadas)
    assert cron.executar(etapas=_sete(chamadas, sync_transactions=falha)) == 0   # PARTIAL → exit 0
    assert chamadas[-3:] == ["enviar_pagamentos", "enfileirar_baixas", "drenar_outbox"]
    assert conexao.steps[3]["status"] == "ERRO" and conexao.final["st"] == "PARTIAL"
    assert conexao.final["e"].startswith("sync_transactions:")


def test_prazo_global_estourado_vira_partial_exit_1_e_solta_o_lock(conexao, relogio):
    chamadas: list = []
    lenta = etapa("sync_customers", avanca=1801, relogio=relogio, chamadas=chamadas)   # passa dos 30 min
    assert cron.executar(etapas=_sete(chamadas, sync_customers=lenta), relogio=relogio) == 1
    assert chamadas == ["sync_customers"]                                  # as outras nem começam
    assert [s["status"] for s in conexao.steps[1:]] == ["PULADA"] * 6
    assert conexao.final["st"] == "PARTIAL" and conexao.unlock


def test_prazo_global_no_meio_do_sync_fecha_o_gerador(conexao, relogio, monkeypatch):
    monkeypatch.setenv("CRON_DEADLINE_S", "60")
    fechado = []

    def paginas(_ex, _parar):
        try:
            for i in range(100):
                relogio.t += 10   # cada página leva 10 s
                yield {"status": "progress", "page": i}
        finally:
            fechado.append(True)   # ex.: o envio solta o próprio lock aqui
    lenta = cron.Etapa("sync_orders", 600, paginas)
    assert cron.executar(etapas=(lenta,), relogio=relogio) == 1
    assert fechado == [True]
    assert conexao.steps[0]["status"] == "ERRO" and "prazo global (1 min)" in conexao.steps[0]["error"]


def test_limite_da_etapa_estoura_e_a_proxima_roda(conexao, relogio):
    def paginas(_ex, _parar):
        for i in range(10):
            relogio.t += 60
            yield {"status": "progress", "page": i}
    chamadas: list = []
    lenta = cron.Etapa("sync_customers", 180, paginas)   # 3 min
    seguinte = etapa("sync_orders", {"total": 2}, chamadas=chamadas)
    assert cron.executar(etapas=(lenta, seguinte), relogio=relogio) == 0   # prazo global ok → exit 0
    assert conexao.steps[0]["status"] == "ERRO" and "limite da etapa (3 min)" in conexao.steps[0]["error"]
    assert chamadas == ["sync_orders"] and conexao.final["st"] == "PARTIAL"


def test_evento_error_do_gerador_vira_erro_da_etapa(conexao):
    com_erro = etapa("sync_orders", [{"status": "starting"}, {"status": "error", "message": "token inválido"}])
    cron.executar(etapas=(com_erro,))
    assert conexao.steps[0]["status"] == "ERRO"


def test_banco_fora_aborta_com_failed_exit_1(conexao):
    chamadas: list = []
    caiu = etapa("sync_orders", erro=OperationalError("SELECT 1", {}, Exception("conexão recusada")), chamadas=chamadas)
    assert cron.executar(etapas=_sete(chamadas, sync_orders=caiu)) == 1
    assert chamadas == ["sync_customers", "sync_orders"]   # não adianta seguir sem banco
    assert conexao.final["st"] == "FAILED" and conexao.unlock


def test_falha_antes_do_pipeline_e_failed_e_solta_o_lock(conexao):
    with patch.object(cron, "_abrir_run", side_effect=RuntimeError("tabela cron_runs não existe")):
        assert cron.executar(etapas=()) == 1
    assert conexao.unlock and conexao.fechada


def test_erro_nao_grava_segredo(conexao):
    vaza = etapa("sync_customers", erro=RuntimeError("401 Bearer abc.def.ghi em postgresql://u:senha123@host/db"))
    with patch("app.integrations.eskolare.customer_sync.mensagem_erro", side_effect=lambda e: str(e)):
        cron.executar(etapas=(vaza,))
    assert "abc.def" not in conexao.final["e"] and "senha123" not in conexao.final["e"]
    assert "Bearer ***" in conexao.final["e"] and "u:***@" in conexao.final["e"]


def test_contagens_resumem_listas():
    c = cron._contagens({"status": "done", "total": 3, "pulados": [{"code": "A"}, {"code": "B"}], "x": {"y": 1}})
    assert c == {"total": 3, "pulados": 2, "pulados_exemplos": [{"code": "A"}, {"code": "B"}]}


def test_lock_conn_do_chamador_e_usado_e_solto(conexao):
    assert cron.executar("manual", lock_conn=conexao, etapas=()) == 0
    assert conexao.triggered_by == "manual" and conexao.unlock
    assert not any("pg_try_advisory_lock" in q for q, _ in conexao.sqls)


def test_kill_switch_solta_lock_recebido(conexao, monkeypatch):
    monkeypatch.setenv("CRON_ENABLED", "false")
    assert cron.executar("manual", lock_conn=conexao) == 0
    assert conexao.unlock


def test_main_cli(conexao):
    with patch.object(cron, "executar", return_value=0) as executar:
        assert cron.main(["--manual", "--desde", "2025-12-10", "--somente-sacados"]) == 0
    args = executar.call_args
    assert args.args == ("manual",) and str(args.kwargs["desde"]) == "2025-12-10" and args.kwargs["somente_sacados"]
    with pytest.raises(SystemExit):
        cron.main(["--somente-sacados"])   # sem --desde não faz sentido



# --- prazo (SPEC_FIX_CRON §1) e diagnóstico (§4) ---------------------------------------------------
def test_deadline_excedido_so_com_relogio_monotonico(relogio):
    assert not cron._deadline_excedido(1000.5, relogio) and cron._deadline_excedido(1000.0, relogio)


def test_nenhuma_checagem_de_prazo_usa_relogio_de_parede():
    import ast
    import inspect
    chamadas = [n for n in ast.walk(ast.parse(inspect.getsource(cron)))
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "time"
                and isinstance(n.func.value, ast.Name) and n.func.value.id == "time"]
    assert chamadas == []   # time.time() contra um prazo monotônico daria "estourado" na hora


def test_execucao_de_14s_com_prazo_de_1800_termina_ok(conexao, relogio, monkeypatch):
    monkeypatch.setenv("MAX_DURATION_SECONDS", "1800")
    chamadas: list = []
    etapas = tuple(etapa(n, {"total": 1}, avanca=2, relogio=relogio, chamadas=chamadas) for n in NOMES)   # 7 × 2 s = 14 s
    assert cron.executar(etapas=etapas, relogio=relogio) == 0
    assert conexao.final["st"] == "OK" and len(chamadas) == 7 and conexao.final["d"] == 14000


def test_max_duration_seconds_estourado_vira_partial_exit_1_e_solta_o_lock(conexao, relogio, monkeypatch):
    monkeypatch.setenv("MAX_DURATION_SECONDS", "1")
    lenta = etapa("sync_customers", avanca=2, relogio=relogio)
    assert cron.executar(etapas=(lenta, etapa("sync_orders")), relogio=relogio) == 1
    assert conexao.final["st"] == "PARTIAL" and conexao.steps[1]["status"] == "PULADA" and conexao.unlock


def test_prazo_aceita_o_nome_antigo(monkeypatch):
    monkeypatch.delenv("MAX_DURATION_SECONDS", raising=False)
    monkeypatch.setenv("CRON_DEADLINE_S", "60")
    assert cron.prazo_maximo_s() == 60
    monkeypatch.setenv("MAX_DURATION_SECONDS", "90")
    assert cron.prazo_maximo_s() == 90


def test_log_de_inicio_tem_o_diagnostico(conexao, caplog, monkeypatch):
    monkeypatch.setenv("RAILWAY_ENVIRONMENT_NAME", "production")
    with caplog.at_level("INFO", logger="app.cron.conciliacao"):
        cron.executar(etapas=())
    linha = next(r.getMessage() for r in caplog.records if "iniciando" in r.getMessage())
    for campo in ("started_at=", "triggered_by=cron", "railway=True", "timezone=", "TZ=", "MAX_DURATION_SECONDS=1800"):
        assert campo in linha, linha


@pytest.mark.parametrize("railway,args,esperado", [(True, [], "cron"), (True, ["--manual"], "manual"), (False, [], "manual")])
def test_triggered_by_fora_do_railway_e_manual(monkeypatch, railway, args, esperado):
    for v in ("RAILWAY_ENVIRONMENT_NAME", "RAILWAY_PROJECT_ID", "RAILWAY_SERVICE_ID"):
        monkeypatch.delenv(v, raising=False)
    if railway:
        monkeypatch.setenv("RAILWAY_SERVICE_ID", "svc")
    with patch.object(cron, "executar", return_value=0) as executar:
        cron.main(args)
    assert executar.call_args.args == (esperado,)
