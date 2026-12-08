"""Configuração ÚNICA de logging do app (chamada no main.py).

Sem isto o root logger fica em WARNING e todo `logger.info` dos módulos
(`eskolare.*`, `auth`, `api`) é descartado — só os logs do uvicorn aparecem.
Módulos só fazem `logging.getLogger(__name__)`; nunca configuram nada.
"""
import logging
import os

FORMAT = "%(asctime)s %(levelname)-7s [%(name)s] %(message)s"


def setup_logging() -> None:
    level = os.getenv("LOG_LEVEL", "INFO").upper()
    logging.basicConfig(level=level, format=FORMAT, datefmt="%H:%M:%S", force=True)
    # Ruído de bibliotecas: o EskolareClient já loga cada request (sem o token)
    for nome in ("httpx", "httpcore", "hpack"):
        logging.getLogger(nome).setLevel(logging.WARNING)
