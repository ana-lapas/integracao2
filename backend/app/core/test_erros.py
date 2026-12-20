"""Erro não tratado numa rota: 500 legível COM header CORS (senão o navegador mostra "Network Error")."""
from fastapi import APIRouter
from fastapi.testclient import TestClient

import main

ORIGEM = "http://localhost:5173"   # padrão de CORS_ORIGINS


def test_excecao_vira_500_com_cors_e_rid():
    rota = APIRouter()

    @rota.get("/_teste/explode")
    def explode():
        raise RuntimeError("SELECT segredo FROM tabela")   # não pode vazar para o corpo

    main.app.include_router(rota)
    try:
        r = TestClient(main.app, raise_server_exceptions=False).get(
            "/_teste/explode", headers={"Origin": ORIGEM, "X-Request-ID": "abc-123"})
    finally:
        main.app.router.routes[:] = [x for x in main.app.router.routes if getattr(x, "path", "") != "/_teste/explode"]
    assert r.status_code == 500
    assert r.headers["access-control-allow-origin"] == ORIGEM
    assert r.json() == {"detail": "Erro interno no servidor. Código para o suporte: rid=abc-123", "rid": "abc-123"}
    assert "segredo" not in r.text
