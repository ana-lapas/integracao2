# SPEC_CUSTOMERS.md — Sincronização de Customers

> Spec da feature em andamento. Quando concluída, esta spec vira histórico.

## Objetivo

Ao clicar "Sincronizar Customers":
1. Buscar TODOS os customers da API Eskolare (paginação completa).
2. Salvar/atualizar em `eskolare_customers` (ON CONFLICT eskolare_uid).
3. Exibir progresso em tempo real na UI (barra).
4. Registrar logs estruturados.

## Backend — endpoint SSE

**Path**: `POST /api/v1/eskolare/sync/customers/stream`
(`POST /api/v1/eskolare/sync/customers` continua existindo: versão bloqueante, retorna JSON — cron/CLI)
**Media type**: `text/event-stream`
**Auth**: `Depends(require_auth)` (Supabase JWT)

### Eventos SSE

| Evento | Quando | Payload |
|---|---|---|
| `starting` | Antes da primeira request | `{"status": "starting"}` |
| `started` | Após obter `count` | `{"status": "started", "total_estimado": 296}` |
| `progress` | A cada página | `{"status": "progress", "page": 1, "total_so_far": 100, "total_estimado": 296, "inseridos": 100, "erros": 0}` |
| `done` | Ao final | `{"status": "done", "total": 296, "inseridos": 296, "erros": 0, "duracao_s": 12.3}` |
| `error` | Falha fatal | `{"status": "error", "message": "..."}` |

### Implementação

- Usar `StreamingResponse(sync_customers_stream(), media_type="text/event-stream")`.
- `sync_customers_stream()` já existe em `customer_sync.py`. Adicionar logs estruturados em cada iteração.
- `logger.info(f"[sync_customers] pagina={page} total_parcial={stats['total']} inseridos={stats['inseridos']} erros={stats['erros']}")`.

## Frontend — hook + botão

### Hook

`useEskolareSyncStream` em `src/hooks/useSkolareSyncStream.ts`:
- Usa `fetch` (não `axios`) para ler o `ReadableStream`.
- Cada evento `progress` chama `onProgress({ atual: total_so_far, total: total_estimado })`.
- `done` chama `onDone(payload)`.

### Botão

`SyncButton` aceita `progress: { atual, total }` e renderiza `<progress value={atual} max={total} />`.

## Regras

- Idempotência: `ON CONFLICT (eskolare_uid) DO UPDATE`.
- Rate limit: `time.sleep(RATE_LIMIT_SLEEP)` entre páginas.
- Checkpoint: `sync_checkpoint` atualizado só no `done`.
- Erro individual: logar em `eskolare_log`, não abortar o lote.

## Tarefas

- [x] Endpoint SSE no `eskolare.py`
- [x] Logs estruturados no `customer_sync.py`
- [x] Hook `useEskolareSyncStream` (corrigir imports de `useRef` e `supabase`)
- [x] `SyncButton` com barra de progresso
- [ ] Testar via `curl` (`curl -N -X POST ...`)
- [ ] Verificar `SELECT COUNT(*) FROM eskolare_customers`