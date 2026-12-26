import os, re, time, logging, uuid
from typing import Optional
from fastapi import FastAPI, Depends, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
import jwt
from sqlalchemy import text

from app.core.logging import rid_atual, setup_logging

setup_logging()   # antes dos imports do app: todo logger.info passa a aparecer

from contextlib import asynccontextmanager  # noqa: E402

from app.api.v1.conciliacao import router as conciliacao_router  # noqa: E402
from app.api.v1.conta_azul import router as conta_azul_router  # noqa: E402
from app.api.v1.eskolare import router as eskolare_router  # noqa: E402
from app.api.v1.identidades import router as identidades_router  # noqa: E402
from app.api.v1.internal import router as internal_router  # noqa: E402
from app.core.security import require_auth  # noqa: E402

logger = logging.getLogger("api")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Laço da fila de baixas (a cada minuto). BAIXAS_WORKER=off desliga (ex.: réplicas extras)."""
    laco = None
    if os.getenv("BAIXAS_WORKER", "on").lower() != "off":
        from app.services.baixas.worker import iniciar_laco
        laco = iniciar_laco()
    yield
    if laco:
        laco.parar.set()


app = FastAPI(title="Conciliação API", lifespan=lifespan)

app.include_router(eskolare_router)
app.include_router(conta_azul_router)
app.include_router(identidades_router)
app.include_router(conciliacao_router)
app.include_router(internal_router)

_RID_OK = re.compile(r"^[A-Za-z0-9-]{1,36}$")   # aceita só ids simples (evita log injection)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    """Loga cada request ao CHEGAR e ao RESPONDER, com request id (rid).

    O rid vem do header X-Request-ID do front (ou é gerado) e volta no
    response → dá para casar a linha do painel 🐞 com a do backend.
    Não loga headers/body (token, CPF, e-mail ficam fora).
    """
    if request.method == "OPTIONS" or request.url.path == "/health":
        return await call_next(request)          # preflight/healthcheck: só ruído
    rid = request.headers.get("x-request-id", "")
    rid = rid if _RID_OK.match(rid) else uuid.uuid4().hex[:8]
    rid_atual.set(rid)                           # os streams SSE citam o rid na mensagem de erro
    logger.info("→ %s %s rid=%s", request.method, request.url.path, rid)
    t0 = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        # Responder AQUI (dentro do CORSMiddleware): se a exceção subisse, o 500 sairia
        # sem header CORS e o navegador mostraria "Network Error". Sem trace nem SQL no corpo.
        logger.exception("✗ %s %s rid=%s", request.method, request.url.path, rid)
        return JSONResponse(
            status_code=500, headers={"X-Request-ID": rid},
            content={"detail": f"Erro interno no servidor. Código para o suporte: rid={rid}", "rid": rid},
        )
    # Em SSE isto marca o início do stream; o fim é logado pelo próprio sync
    logger.info("← %s %s %s %dms rid=%s", response.status_code, request.method,
                request.url.path, (time.perf_counter() - t0) * 1000, rid)
    response.headers["X-Request-ID"] = rid
    return response


app.add_middleware(   # adicionado por último = mais externo: responde preflight e erros com CORS
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:5173").split(","),
    allow_credentials=True, allow_methods=["*"], allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)

SUPABASE_JWT_SECRET = os.getenv("SUPABASE_JWT_SECRET")

def _all(sql: str, params: dict | None = None) -> list[dict]:
    from app.database import SessionLocal
    with SessionLocal() as s:
        return [dict(r._mapping) for r in s.execute(text(sql), params or {}).fetchall()]


@app.get("/health")
def health():
    return {"status": "ok"}