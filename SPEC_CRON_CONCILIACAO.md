# SPEC — Cron de Conciliação Eskolare

## 1. Runtime
- Railway Cron Job `cron-conciliacao` (mesma imagem do backend).
- Entrypoint: `python -m app.cron.conciliacao`.
- Schedule UTC `0 9,21 * * *` (= 06:00/18:00 BRT, offset fixo -03:00).
- Wrapper de execução: `timeout 1800 python -m app.cron.conciliacao` (watchdog 30min).
- Manual: `POST /api/v1/internal/cron/conciliacao` + `X-Cron-Secret`
  (validar com `hmac.compare_digest`). `triggered_by='manual'`.
- Kill switch: `CRON_ENABLED=false` → exit 0 sem executar.

## 2. Proteções
- **Lock:** `pg_try_advisory_lock(hashtext('cron:conciliacao'))` no início;
  `false` → exit 0 (log "já em execução"). `pg_advisory_unlock` no `finally`.
- **Orphan recovery:** no início, `UPDATE cron_runs SET status='FAILED',
  finished_at=now() WHERE job_name='conciliacao' AND status='RUNNING'
  AND started_at < now()-35min`.
- **Retenção:** `DELETE FROM cron_runs WHERE created_at < now()-90d`.
- **Timeout global:** 30 min (`DEADLINE = monotonic() + 1800`). Checar antes
  de cada step e dentro de loops. Estourou → status `PARTIAL`, exit 1, libera
  lock no `finally`.
- **Soft limit por step** (soma > 30min, mas deadline global prevalece):
  sync_customers 3min, sync_orders 5min, sync_payments 5min,
  sync_transactions 10min, enviar_pagamentos 10min, enfileirar_baixas 3min,
  drenar_outbox 10min. Estourou → step ERRO, continua próximo.
- **HTTP externo:** `httpx.Timeout(connect=5, read=30, write=10, pool=5)` +
  retry 2x (5s, 15s). Após retry → step ERRO.

## 3. Memória (anti-vazamento)
- NUNCA carregar tudo em RAM. Processar **1 página por vez**:
  customers 100, orders 50, payments 50, transactions 500.
- Banco: `yield_per` / `fetchmany(200)` / `stream_results`.
- Após cada página: `session.expunge_all()` + `gc.collect()`.
- Logger estruturado (não acumular em lista). HTTP client com `with` por página.
- `peak_memory_mb = tracemalloc.get_traced_memory()[1] / 1024**2` (1x/step).
- Pool DB: `pool_size=5, max_overflow=2`. Não segurar conexão por step inteiro.
- Validação: 6.000 tx → pico < 256 MB.

## 4. Idempotência
- Sync: `ON CONFLICT (eskolare_uid) DO UPDATE` (já existe).
- Step 5 (enviar): re-consultar `conta_azul_receita_id IS NULL` antes de
  enviar; lock por payment (`pg_try_advisory_lock(hashtext('enviar:'||payment_uid))`).
- Step 6 (baixa): `outbox_jobs.dedup_key = "baixa:{batch_uid}"`,
  `INSERT ... ON CONFLICT (dedup_key) DO NOTHING`.
- Rodar 2x seguidas: mesmos envios, mesmos jobs, sem duplicar.

## 5. Pipeline (ordem obrigatória)
1. sync_customers → 2. sync_orders → 3. sync_payments → 4. sync_transactions
→ 5. enviar_pagamentos → 6. enfileirar_baixas → 7. drenar_outbox.

- Steps 5/6 dependem de 3/4; se sync falhar, ainda rodam com dados existentes.
- Step 7: se `WORKER_MODE=continuous`, registrar `{skipped:"worker contínuo"}`;
  senão, chamar `processar_job_id` até esvaziar ou 10 min.
- Falha de um step não aborta os seguintes (exceto erro de conexão com banco).
- Cada step grava `steps` jsonb via UPDATE parcial:
  `{step, status, duration_ms, counts, error}`.

## 6. Elegibilidade (REUSAR funções da Conciliação — não duplicar)
**Enviar payment (step 5):** todas verdadeiras:
- order existe no banco (senão skip `motivo='pedido não sincronizado'`);
- `eskolare_orders.conta_azul_receita_id IS NULL`;
- ≥ 1 batch;
- nenhum batch `REVERTED` (parcial → `VERIFICAR`, humano decide);
- ≥ 1 batch em `AVAILABLE`/`WITHDRAWN`/`COMPLETED`;
- `REVERTED` total → `IGNORADO`.

**Enfileirar baixa (step 6):** todas verdadeiras:
- `batch_status IN ('WITHDRAWN','COMPLETED')`;
- `conta_azul_parcela_id IS NOT NULL`;
- `conta_azul_baixa_id IS NULL`;
- `status_envio='PENDENTE_ENVIO'` OU (`'ERRO'` + `last_error` transitório 5xx/timeout).
- **NÃO re-tentar** 404 "Parcela não encontrada" (permanente → manual).

## 7. Persistência do run (`cron_runs`)
- INSERT no início (`status='RUNNING'`, `triggered_by`, `started_at=now()`).
- UPDATE parcial de `steps` após cada step (não acumular em RAM).
- UPDATE final: `status` (OK/PARTIAL/FAILED), `finished_at`, `duration_ms`,
  `steps`, `peak_memory_mb`, `error_summary` (primeiro erro, ≤500 chars).
- Exit code: 0 (OK/PARTIAL), 1 (FAILED).

## 8. Segurança
- `CRON_SECRET` em env var (nunca hardcoded/logado).
- Redigir `Authorization`/`Bearer`/senhas nos logs.
- `hashtext('cron:conciliacao')` para não colidir com outros jobs.

## 9. Qualidade de código
- Type hints em todas as funções.
- Comentários de negócio em cada `if` não-óbvio.
- `try/finally` garantindo unlock + close HTTP + close DB.
- Sem `print`; logger estruturado com `cron_run_id`, `step`, `duration_ms`.
- Sem `while True` infinito; loops com check de deadline.
- Cobertura do módulo cron > 85%.

## 10. Testes obrigatórios
- Lock ocupado (2 processos) → segundo exit 0 sem executar.
- Orphan recovery: run >35min RUNNING → FAILED no próximo run.
- Pipeline feliz com fixtures.
- Step 4 falha → PARTIAL, steps 5/6 rodam.
- Deadline 30min simulado (sleep) → PARTIAL, lock liberado, exit 1.
- Memória: 6.000 tx com `tracemalloc` < 256 MB.
- Idempotência: rodar 2x sem duplicar envios/jobs.
- Elegibilidade step 5: pedido não sincronizado skip com motivo; REVERTED
  parcial skip; já enviado não reenvia; REVERTED total ignorado.
- Elegibilidade step 6: WITHDRAWN+parcela+sem baixa enfileira; ERRO 404 não
  enfileira; PENDING não enfileira.
- Payload tolerante (campo novo/removido, `document=""`, `installment` nulo).
- `CRON_ENABLED=false` → exit 0.
- Endpoint manual: secret inválido → 401; válido → triggered_by='manual'.

## 11. Reuso obrigatório (não reimplementar)
- Funções core de sync (extrair da rota se necessário; rota usa a mesma função).
- Função do "Enviar pedido" (mesma de Pagamentos/Pedidos/Conciliação).
- `ca_status`, `motivo_bloqueio`, `validar_envio_pagamento`, `validar_baixa`
  (importar da Conciliação).
- Worker/`processar_job_id` para step 7.

## 12. Não fazer
- Não carregar tudo em memória.
- Não chamar HTTP do próprio backend.
- Não duplicar regra de elegibilidade.
- Não rodar sem advisory lock.
- Não re-tentar erro permanente (404).
- Não deixar processo sem timeout global.
- Não alterar schema de `eskolare_*`.