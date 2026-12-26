"""Disparo manual: POST /api/v1/internal/cron/conciliacao com X-Cron-Secret (spec §1, §8)."""
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import internal
from app.cron import conciliacao as cron

URL = "/api/v1/internal/cron/conciliacao"


@pytest.fixture
def cliente(monkeypatch):
    monkeypatch.setenv("CRON_SECRET", "s3gr3do-de-teste")
    monkeypatch.setenv("CRON_ENABLED", "true")
    app = FastAPI()
    app.include_router(internal.router)
    return TestClient(app)


class ThreadNaHora:
    """Roda o alvo na hora (o teste vê o efeito sem esperar a thread)."""

    def __init__(self, target, args=(), **_k):
        self.target, self.args = target, args

    def start(self):
        self.target(*self.args)


@pytest.mark.parametrize("headers", [{}, {"X-Cron-Secret": "errado"}, {"X-Cron-Secret": ""}])
def test_segredo_ausente_ou_invalido_401(cliente, headers):
    with patch.object(cron, "tentar_lock") as lock:
        assert cliente.post(URL, headers=headers).status_code == 401
    lock.assert_not_called()


def test_sem_cron_secret_configurado_a_rota_fica_fechada(cliente, monkeypatch):
    monkeypatch.delenv("CRON_SECRET")
    assert cliente.post(URL, headers={"X-Cron-Secret": "qualquer"}).status_code == 401


def test_segredo_valido_dispara_com_triggered_by_manual(cliente):
    conn = object()
    with patch.object(cron, "tentar_lock", return_value=conn), patch.object(cron, "executar", return_value=0) as executar, \
         patch.object(internal.threading, "Thread", ThreadNaHora):
        r = cliente.post(URL, headers={"X-Cron-Secret": "s3gr3do-de-teste"})
    assert r.status_code == 202 and r.json()["triggered_by"] == "manual"
    executar.assert_called_once_with("manual", lock_conn=conn)


def test_ja_em_execucao_409(cliente):
    with patch.object(cron, "tentar_lock", return_value=None):
        assert cliente.post(URL, headers={"X-Cron-Secret": "s3gr3do-de-teste"}).status_code == 409


def test_desligado_409(cliente, monkeypatch):
    monkeypatch.setenv("CRON_ENABLED", "false")
    with patch.object(cron, "tentar_lock") as lock:
        assert cliente.post(URL, headers={"X-Cron-Secret": "s3gr3do-de-teste"}).status_code == 409
    lock.assert_not_called()


def test_falha_na_thread_so_vai_para_o_log():
    with patch.object(cron, "executar", side_effect=RuntimeError("x")):
        internal._rodar(object())   # não propaga: a thread não derruba o servidor
