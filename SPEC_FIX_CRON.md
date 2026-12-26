# SPEC — Fixes cron conciliação Eskolare

## 1. Bug crítico — falso timeout de 30 min (run 1)
Sintoma: `PARTIAL` em 14,9s com `"prazo global de 30 min"`. Causa provável:
deadline criado com `time.monotonic()` e comparado com `time.time()` (ou
vice-versa) — `time.time() >= monotonic_deadline` é sempre `True`.

**Fix:**
- Usar `time.monotonic()` na criação do `DEADLINE` **e** em toda checagem.
- Centralizar em `_deadline_excedido(deadline) -> bool`.
- Revisar todos os checks (antes de cada step, dentro de loops de sync/
  enfileiramento/drenagem).
- Teste: 14s com `MAX_DURATION_SECONDS=1800` → `OK`; deadline real estourado
  (mock monotonic / `MAX_DURATION_SECONDS=1` + sleep) → `PARTIAL`, exit 1,
  lock liberado.

## 2. Otimização — `enviar_pagamentos` varrendo 146 `aguardando_identidade`
Sintoma: 170 pulados (146 aguardando identidade), 45,7s sem enviar nada.

**Fix:**
- Filtrar na query inicial os pagamentos que não podem ser enviados neste
  run (já enviados e `aguardando_identidade`) antes do loop.
- Manter `counts`: `pulados`, `aguardando_identidade`, `pulados_exemplos`
  (até 3) — computados da query, sem iterar um a um.
- Critério de "identidade pronta": usar campo existente (ex.:
  `customer_uid`/mapeamento CA); se não existir, filtrar por "sem
  `conta_azul_receita_id` e identidade resolvida" e documentar no código.
- Teste: cenário 170 (24 enviados, 146 aguardando, 0 elegíveis) → step
  <5s, `total=0`, `pulados=170`, `aguardando_identidade=146`.

## 3. Observabilidade — `baixas_verificar: 12`
Sintoma: 12 em `sync_transactions` e `enfileirar_baixas`, `baixas_na_fila=0`.
Comportamento correto (RN-15 chargeback).

**Fix:** adicionar em `counts` até 5 `batch_number` de `baixas_verificar`
para confirmar que são os 12 do chargeback. Não enfileirar baixa (RN-15
mantido).

## 4. Diagnóstico de agendamento
Sintoma: run 3 às 00:00 BRT (03:00 UTC); esperado 06h/18h BRT.

**Fix (só log, não alterar schedule):** no início do `main()`, logar
`started_at`, `triggered_by`, timezone detectado (`datetime.now().
astimezone().tzinfo` ou `TZ`), `MAX_DURATION_SECONDS`. Documentar em
`docs/INTEGRACAO-ESKOLARE.md` que o schedule Railway é `0 9,21 * * *` (UTC)
e o container não deve forçar timezone local.

## Restrições
- Não alterar elegibilidade, payload de envio/baixa, schema.
- Manter formato de `cron_runs.steps` (jsonb).
- Type hints, comentários de negócio, testes cobrindo os 4 itens.
- NÃO commitar; devolver diff + `pytest tests/cron/ -v`.