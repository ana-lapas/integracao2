# ---- base: comum a dev e prod ----
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# ---- dev: + pytest, código vem por bind mount ----
FROM base AS dev
COPY requirements-dev.txt .
RUN pip install --no-cache-dir -r requirements-dev.txt
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]

# ---- prod: código dentro da imagem, usuário sem privilégios ----
FROM base AS prod
COPY . .
RUN useradd -m appuser && chown -R appuser /app
USER appuser
# 'exec' faz o uvicorn receber o SIGTERM do Railway e encerrar sem cortar requests
CMD ["sh", "-c", "exec uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}"]