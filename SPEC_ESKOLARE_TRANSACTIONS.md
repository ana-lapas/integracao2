# SPEC — Eskolare Transactions → Banco local → Conta Azul (baixa)

## 1. Objetivo
Consumir `GET /api/integrations/eskolare/financial/transactions/`, persistir tudo
no banco local (espelho + estado de sync) e dar baixa no Conta Azul quando o
dinheiro efetivamente entrar na conta da escola. Conta Azul é downstream —
nunca decide regra.

## 2. Contexto de negócio
Cada venda gera: `order` → `payment` → N `batches` (parcelas) → 3 `transactions`
por batch:
- `sale` (credit) — bruto
- `commission-payable` (debit) — taxa Eskolare
- `commission-receivable` (credit) — comissão devolvida (contraparte diferente)

Fluxo: venda (`auth_date`) → retenção (`release_period`) → liquidação (`date`)
→ dedução da taxa → líquido na conta Eskolare → saque (`withdrawal`) → conta escola.

**Regra de ouro:** a taxa é conhecida desde o `pending` e acompanha o `sale`
em todos os status. Não precisa esperar o saque pra saber o valor.

## 3. Modelo de dados

**Existentes (não alterar):** `eskolare_orders` (receita CA + `conta_azul_parcelas jsonb`),
`eskolare_payments` (`conta_azul_baixa_id` legado).

**Novas:**
- `eskolare_batches` — 1 batch = 1 parcela; carrega agregados + `conta_azul_parcela_id` + `conta_azul_baixa_id`
- `eskolare_transactions` — 1 linha por `transaction.uid` (fonte de verdade)
- `outbox_jobs` — fila assíncrona

**Decisão:** `eskolare_payments.conta_azul_baixa_id` é singular e não comporta
`installments > 1`. Verdade fica em `eskolare_batches.conta_azul_baixa_id`. Preencher
a do payment só quando `installments = 1`. Payment totalmente baixado =
`bool_and(conta_azul_baixa_id IS NOT NULL) FROM eskolare_batches WHERE payment_uid = $1`.

## 4. API
`GET {base}/api/integrations/eskolare/financial/transactions/`
- Bearer token
- Query: `date_updated_after` (ISO 8601 com offset), `page`
- Seguir `next` até `null` (nunca calcular por `count`)
- Timezone: `America/Sao_Paulo` (-03:00). Persistir como `timestamptz`.

## 5. Regras de negócio

### 5.1. Upsert hierárquico (ordem de FK)
order ← payment ← batch ← transaction

text
Extrair de baixo pra cima do payload aninhado (`batch.payment.order.customer`).

### 5.2. `batch_status` derivado (não vem do payload)
Precedência: `REVERTED > WITHDRAWN > COMPLETED > AVAILABLE > PENDING`.
```sql
CASE WHEN bool_or(status='reverted') THEN 'REVERTED'
     WHEN bool_or(status='withdrawn') THEN 'WITHDRAWN'
     WHEN bool_or(status='completed') THEN 'COMPLETED'
     WHEN bool_or(status='available') THEN 'AVAILABLE'
     ELSE 'PENDING' END
Motivo: estorno é atômico (sale + comissões voltam juntos).

5.3. net_amount = sale − commission-payable
NÃO incluir commission-receivable — contraparte é Eskolare → Skoolare
(não o cliente). Misturar infla receita e distorce DRE.
Ex.: 6896.05 − 551.29 = 6344.76.

5.4. NUNCA usar cleared como gatilho
cleared é sempre false em todos os samples (legado). Use status.
❌ if tx.cleared and tx.status == 'withdrawn'
✅ if tx.status in ('withdrawn', 'completed')

5.5. Trigger de baixa
Baixa quando: batch_status ∈ {WITHDRAWN, COMPLETED} e
status_envio ∈ {PENDENTE_ENVIO, ERRO} e conta_azul_baixa_id IS NULL.
NÃO baixar em AVAILABLE (dinheiro ainda na conta Eskolare).

sql
SELECT b.id, b.eskolare_uid, b.batch_number, b.net_amount,
       b.conta_azul_parcela_id, b.conta_azul_ambiente, b.installment,
       o.eskolare_uid AS order_uid, o.conta_azul_receita_id, o.conta_azul_parcelas,
       p.code AS payment_code, sale_tx.date AS data_pagamento
FROM eskolare_batches b
JOIN eskolare_orders o ON o.eskolare_uid = b.order_uid
JOIN eskolare_payments p ON p.eskolare_uid = b.payment_uid
JOIN eskolare_transactions sale_tx
     ON sale_tx.batch_uid = b.eskolare_uid
    AND sale_tx.event='sale' AND sale_tx.type='credit'
WHERE b.batch_status IN ('WITHDRAWN','COMPLETED')
  AND b.status_envio IN ('PENDENTE_ENVIO','ERRO')
  AND b.conta_azul_baixa_id IS NULL;
5.6. Resolver id_parcela
Vem de order.conta_azul_parcelas casando indice == batch.installment (1-based).
Se installment nulo ou parcela não encontrada → NÃO baixar, logar
InconsistencyError.

5.7. Payload da baixa (POST /v1/financeiro/baixas)
python
{
  "id_parcela": parcela_id,
  "data_pagamento": sale_tx.date.date().isoformat(),
  "conta_financeira": CONTA_FINANCEIRA_UUID,
  "metodo_pagamento": "TRANSFERENCIA_BANCARIA",
  "composicao_valor": {"valor_bruto": float(batch.net_amount),
                       "desconto":0,"juros":0,"multa":0,"taxa":0},
  "observacao": f"Baixa Eskolare. Batch {batch.batch_number}. "
                f"Bruto {gross:.2f}, taxa {commission:.2f}, líquido {net:.2f}."
}
valor_bruto = net_amount, taxa = 0. Motivo: taxa já foi registrada
no evento de criação (detalhe_valor.taxa); re-registrar duplica em relatórios.
Alternativa (se financeiro exigir): valor_bruto = gross, taxa = commission
(CA calcula líquido). Validar em sandbox.

5.8. data_pagamento
withdrawal.date se existir; senão sale_tx.date. NUNCA auth_date
(competência) nem due_date (vencimento). São datas contábeis, não de caixa.

5.9. Estorno pós-baixa
REVERTED antes de baixa → status_envio = 'IGNORADO', nada no CA.

REVERTED após baixa → criar evento de contas a pagar com net_amount,
categoria "Estorno Eskolare", referencia_externa = eskolare:{batch}:reversal,
marcar status_envio = 'ESTORNADO'.

6. Algoritmo de sync
6.1. Watermark
watermark = MAX(fetched_at) - 10min (overlap de segurança). Fallback:
2020-01-01T00:00:00-03:00. Sync incremental por date_updated_after —
captura transições de status que disparam baixa/cancelamento.

6.2. Fluxo
text
sync_transactions():
  watermark = compute_watermark()
  url = base + "?date_updated_after=" + watermark
  LOOP:
    resp = GET url; if != 200: LOG; RETURN
    PARA CADA tx EM resp.results:
      order_uid   = upsert_order(tx.batch.payment.order)
      payment_uid = upsert_payment(tx.batch.payment, order_uid)
      batch_uid   = upsert_batch(tx.batch, payment_uid, order_uid, tx.installment)
      upsert_transaction(tx, batch_uid)
      if tx.status != previous_status:
        recompute_batch(batch_uid); evaluate_transition(batch_uid)
    if resp.next is null: BREAK
    url = resp.next
6.3. evaluate_transition
python
def evaluate_transition(db, batch_uid):
    b = load_batch(batch_uid)
    if b.batch_status == 'REVERTED':
        if b.conta_azul_baixa_id is not None:
            enqueue('ESKOLARE_REVERSE_BAIXA', b, dedup=f"reverse:{b.batch_number}")
        else:
            b.status_envio = 'IGNORADO'
        return
    if b.batch_status in ('WITHDRAWN','COMPLETED'):
        if b.conta_azul_baixa_id is None and b.status_envio in ('PENDENTE_ENVIO','ERRO'):
            enqueue('ESKOLARE_CREATE_BAIXA', b, dedup=f"baixa:{b.batch_number}")
7. Idempotência
Camada	Chave	Mecanismo
Sync transactions	eskolare_transactions.eskolare_uid	UPSERT ON CONFLICT
Sync batches	eskolare_batches.eskolare_uid + batch_number	UPSERT ON CONFLICT
Outbox	outbox_jobs.dedup_key	INSERT ON CONFLICT DO NOTHING
Baixa CA	eskolare_batches.conta_azul_baixa_id	Consultar antes; no-op se não nulo
Parcela CA	eskolare_batches.conta_azul_parcela_id	Unique
Crash entre 200 e persistência: antes de retentar, GET da parcela no CA
(/v1/financeiro/parcelas/{id}). Se status = RECEBIDO, salvar baixa_id
retornado e marcar feito, sem novo POST.
Concorrência: SELECT ... FOR UPDATE SKIP LOCKED no claim do outbox.

8. Casos de borda
installments > 1: cada batch vira 1 baixa na parcela de mesmo indice.
eskolare_payments.conta_azul_baixa_id fica NULL (legado).

customer.document = "": manter vazio. Se CA exige id_cliente, precisa
fallback (cliente genérico ou bloquear + alerta). Confirmar com financeiro.

REVERTED + status_envio = PENDENTE_ENVIO: marcar IGNORADO. Nada no CA.

Reenvio de baixa: se conta_azul_baixa_id IS NOT NULL → no-op.

9. Config (env)
text
ESKOLARE_API_BASE_URL, ESKOLARE_API_TOKEN
CONTA_AZUL_API_BASE_URL, CONTA_AZUL_TOKEN
CONTA_AZUL_CONTA_FINANCEIRA_UUID, CONTA_AZUL_AMBIENTE
SYNC_OVERLAP_MINUTES=10, OUTBOX_MAX_ATTEMPTS=8
OUTBOX_BACKOFF_SECONDS=60,300,1800,7200,21600
10. Observabilidade
Métricas: eskolare_sync_pages_total,
eskolare_transactions_upserted_total{status_transition},
eskolare_batches_recomputed_total{batch_status},
conta_azul_baixas_created_total, conta_azul_baixas_failed_total{reason},
outbox_lag_seconds (p95).

Logs estruturados: batch_number, payment_code, eskolare_uid,
conta_azul_baixa_id, correlation_id.

Alertas: outbox_lag_seconds > 900; baixas_failed > 5/10min;
batch WITHDRAWN sem conta_azul_parcela_id.

11. Testes (fixtures reais)
Fixture	Cenário	Esperado
SPL-3GL99TQ	3 tx reverted	REVERTED, IGNORADO, sem job
SPL-64XVVSK	3 tx pending	PENDING, sem job
SPL-5F68SE5 (inst=6)	3 tx reverted	REVERTED, IGNORADO
Novo available	3 tx available	AVAILABLE, sem job
Novo withdrawn	3 tx withdrawn	WITHDRAWN, job CREATE_BAIXA
Idempotência: sync 2x → mesmas linhas, sem duplicar.

Crash: simular 200 do POST sem persistir → reconciliar via GET, sem novo POST.

12. Pontos em aberto (validar antes de codar)
Payload AVAILABLE real — commission-payable acompanha sale?

Payload WITHDRAWN/COMPLETED real — withdrawal != null? Qual campo traz data do saque?

valor_bruto baixa: net com taxa=0 ou gross com taxa=commission? Testar em sandbox.

Estorno pós-baixa: CA aceita cancelar parcela RECEBIDO?

commission-receivable fica fora do net_amount? (confirmar)

13. Ordem de implementação
Upserts + sync (§6) — 120 tx sem duplicar

Recompute + state machine (§5.2, §5.3) — testes com fixtures

Outbox + worker (§6.3) — job baixa quando WITHDRAWN

Worker baixa (§5.6, §5.7) — POST + persistir baixa_id

Reconciliação semanal — conta_azul_baixa_id local vs GET CA

Backfill das 120 tx via mesmo pipeline

text

---

## O que foi cortado (economia de tokens)

- **Diagramas ASCII** longos → substituídos por 1 linha de fluxo.
- **Blocos de código repetidos** → mantive só o essencial (SQL de trigger, payload, `evaluate_transition`).
- **Explicações verbose** das regras → 1–2 linhas cada, mantendo o "porquê".
- **Tabela de upsert com 15 colunas** → removida (o dev lê do schema).
- **Seção 3.3** reformatada em 1 parágrafo.
- **Config/env** em 1 bloco compacto.
- **Seções 10, 11, 12, 13** condensadas em tabelas/listas.