"""Fixtures do cron. Nenhum teste toca o banco real nem APIs externas: a conexão é falsa."""
import json
from unittest.mock import MagicMock, patch

import pytest

from app.cron import conciliacao as cron


class ConexaoFalsa:
    """Imita a Connection do SQLAlchemy só no que o cron usa, guardando o que foi gravado em cron_runs."""

    def __init__(self, lock: bool = True, orfaos: int = 0) -> None:
        self.lock, self.orfaos = lock, orfaos
        self.sqls: list[tuple[str, dict | None]] = []
        self.steps: list[dict] = []
        self.final: dict | None = None
        self.triggered_by: str | None = None
        self.unlock = self.fechada = False

    def execute(self, sql, params=None):
        q = str(sql)
        self.sqls.append((q, params))
        r = MagicMock()
        r.rowcount = 0
        if "pg_try_advisory_lock" in q:
            r.scalar.return_value = self.lock
        elif "pg_advisory_unlock" in q:
            self.unlock = True
        elif "INSERT INTO public.cron_runs" in q:
            self.triggered_by = params["t"]
            r.scalar_one.return_value = 42
        elif "steps = steps ||" in q:
            self.steps += json.loads(params["s"])
        elif "SET status = :st" in q:
            self.final = params
        elif "status = 'FAILED'" in q:
            r.rowcount = self.orfaos
        return r

    def commit(self) -> None:
        pass

    def close(self) -> None:
        self.fechada = True


@pytest.fixture
def conexao(monkeypatch):
    """Conexão falsa no lugar de engine.connect(); kill switch ligado; prazo padrão."""
    monkeypatch.setenv("CRON_ENABLED", "true")
    monkeypatch.delenv("CRON_DEADLINE_S", raising=False)
    monkeypatch.delenv("WORKER_MODE", raising=False)
    conn = ConexaoFalsa()
    with patch.object(cron.engine, "connect", return_value=conn):
        yield conn


class Relogio:
    """Relógio controlado: cada etapa falsa avança o tempo que quiser, sem dormir."""

    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def relogio():
    return Relogio()


def etapa(nome: str, resultado=None, erro: Exception | None = None, avanca: float = 0.0, relogio: Relogio | None = None,
          limite_s: float = 600, chamadas: list | None = None) -> cron.Etapa:
    """Etapa falsa: devolve `resultado` (dict ou lista de eventos), levanta `erro` ou consome tempo."""
    def rodar(_ex, _parar):
        if chamadas is not None:
            chamadas.append(nome)
        if relogio is not None:
            relogio.t += avanca
        if erro:
            raise erro
        if isinstance(resultado, list):
            return iter(resultado)
        return resultado if resultado is not None else {"ok": 1}
    return cron.Etapa(nome, limite_s, rodar)
