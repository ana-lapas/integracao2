# SPEC_PAYMENTS.md — Sincronização de Payments

> Fase 3. Depende de `SPEC_ORDERS.md` (order precisa existir para `order_uid`).

## Objetivo

Ao clicar "Sincronizar Pagamentos":
1. Buscar TODOS os payments da API Eskolare (cursor incremental por `date_updated`).
2. Salvar/atualizar em `eskolare_payments` (ON CONFLICT `eskolare_uid`).
3. Linkar `order_uid` via `order_number` → `eskolare_orders` (lookup em lote por página).
4. Exibir progresso em tempo real (SSE).
5. Aba `/payments` com lista, filtros e drill-down (mesmo padrão visual de `/orders`).
6. Logs estruturados com `rid`.

## Decisões fechadas (não perguntar)

- **Fonte de verdade**: tabela `eskolare_payments`. `orders.payments` (JSONB) é snapshot da sync de orders, não atualiza se o payment mudar depois.
- **Dados do cartão NÃO são salvos**: `funding_instrument` (`holder`, `first_digits`, `last_digits`, `exp_month`, `exp_year`) é **descartado** (PCI). Salvar só `payment_method` (nome da bandeira + group + brand).
- **Parcelamento salvo completo**: `installments`, `installment_amount`, `interest_rate`, `interest_amount`, `monthly_interest_rate`, `late_payment_fine`. Expansão em N parcelas no CA = fase CA.
- **`order_uid`**: populado via lookup `order_number` → `eskolare_orders.eskolare_uid`. Se order não existe → **NULL** + log `payment_order_nao_encontrado`. Coluna `order_uid` passa a ser **NULL-able**.
- **`amount`** = `total` da API. **`date_paid`** = `auth_date` da API.
- **`captured_amount < total`** (`partially-charged`): salvar os dois. A fase CA decide qual usar para baixa.
- **`TUI-*`** (`Taxa de Material`, `Pré Matrícula`, `Multa de cancelamento`): tratados igual a `ORD-*`. Têm `order_number` que mapeia para uma order.
- **`code`**: identificador único (`ORD-*`/`TUI-*`). Índice único.

## Migrations

```sql
ALTER TABLE public.eskolare_payments
  ALTER COLUMN order_uid DROP NOT NULL;

ALTER TABLE public.eskolare_payments
  ADD COLUMN IF NOT EXISTS order_number          VARCHAR(100),
  ADD COLUMN IF NOT EXISTS code                  VARCHAR(100),
  ADD COLUMN IF NOT EXISTS label                 TEXT,
  ADD COLUMN IF NOT EXISTS charge_status         VARCHAR(50),
  ADD COLUMN IF NOT EXISTS due_date              TIMESTAMPTZ,
  ADD COLUMN IF NOT EXISTS late_payment_due_date TIMESTAMPTZ,
  ADD COLUMN IF NOT EXISTS date_created          TIMESTAMPTZ,
  ADD COLUMN IF NOT EXISTS subtotal              NUMERIC(12,2),
  ADD COLUMN IF NOT EXISTS addition_amount       NUMERIC(12,2),
  ADD COLUMN IF NOT EXISTS discount_amount       NUMERIC(12,2),
  ADD COLUMN IF NOT EXISTS interest_amount       NUMERIC(12,2),
  ADD COLUMN IF NOT EXISTS interest_rate         NUMERIC(12,6),
  ADD COLUMN IF NOT EXISTS installments          INTEGER,
  ADD COLUMN IF NOT EXISTS installment_amount    NUMERIC(12,2),
  ADD COLUMN IF NOT EXISTS captured_amount       NUMERIC(12,2),
  ADD COLUMN IF NOT EXISTS refunded_amount       NUMERIC(12,2),
  ADD COLUMN IF NOT EXISTS late_payment_fine     NUMERIC(12,2),
  ADD COLUMN IF NOT EXISTS monthly_interest_rate NUMERIC(12,6),
  ADD COLUMN IF NOT EXISTS payment_method        JSONB;

-- ⚠️ funding_instrument NÃO existe (dados do cartão descartados por PCI)

CREATE UNIQUE INDEX IF NOT EXISTS uq_esk_payments_code
  ON public.eskolare_payments (code) WHERE code IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_esk_payments_order_number
  ON public.eskolare_payments (order_number);
CREATE INDEX IF NOT EXISTS idx_esk_payments_status
  ON public.eskolare_payments (status);
CREATE INDEX IF NOT EXISTS idx_esk_payments_date_updated
  ON public.eskolare_payments (date_updated DESC);
```
Colunas existentes que continuam: eskolare_uid, order_uid (agora nullable), status, amount, date_paid, date_updated, conta_azul_baixa_id, status_envio, mensagem_erro, tentativas_envio, sincronizado_em, updated_at.

Backend
app/integrations/eskolare/payments.py (novo)
upsert_payment(raw) -> bool — valida uid; mapper:

eskolare_uid = raw["uid"]

code, label, order_number, status, charge_status

amount = Decimal(raw["total"])

subtotal, addition_amount, discount_amount, interest_amount

interest_rate, monthly_interest_rate, late_payment_fine (nullable)

installments = int(raw["installments"]) se não nulo

installment_amount, captured_amount, refunded_amount

date_paid = _parse_iso(raw.get("auth_date"))

due_date, late_payment_due_date, date_created, date_updated

payment_method = raw.get("payment_method") (JSONB)

funding_instrument NÃO é lido (descartado)

order_uid = lookup por order_number (passado pelo orquestrador, não feito dentro do upsert — para permitir lookup em lote)

UPSERT com ON CONFLICT (eskolare_uid) DO UPDATE (não sobrescrever conta_azul_baixa_id/status_envio)

listar_payments(limit, offset, status=None, order_number=None, search=None) → {"total": n, "items": [...]}. SELECT parametrizado, ORDER BY date_paid DESC NULLS LAST, date_updated DESC. search em code, label, order_number.

_log_erro — reutilizar de utils.py.

app/integrations/eskolare/payment_sync.py (novo)
_sync_eventos() — gerador SSE: starting → started{total_estimado} → progress{page, total_so_far, total_estimado, inseridos, erros} → done{total, inseridos, erros, duracao_s}.

params: {"ordering": "-date_updated", "limit": 100, "offset": offset, "site": settings.seller_slug}.

Cursor incremental: ler sync_checkpoint.last_sync_timestamp (func_name='eskolare_payments'); parar quando date_updated < last_sync.

Lookup order_uid em lote: por página, 1 query SELECT order_number, eskolare_uid FROM eskolare_orders WHERE order_number = ANY(:order_numbers). Não 1 query por payment.

Escrita em lote: 1 transação por página. Fallback linha a linha só se o lote falhar.

sync_payments() (blocking) + sync_payments_stream() (SSE).

MAX_PAGES, RATE_LIMIT_SLEEP, verificar_sync_velho iguais a customer_sync.py.

app/api/v1/eskolare.py — 3 endpoints
POST /api/v1/eskolare/sync/payments (blocking, cron).

POST /api/v1/eskolare/sync/payments/stream (SSE, UI).

GET /api/v1/eskolare/payments?limit=50&offset=0&status=&order_number=&search=.

Todos com Depends(require_auth).

Frontend
src/types/index.ts
EskolarePayment (todos os campos, sem funding_instrument).

src/pages/Payments.tsx (nova) + rota /payments
Aplicar o padrão visual de /orders (AppLayout, PageHeader, SummaryCard, DataTable, StatusBadge, Drawer).

Topo:

PageHeader "Pagamentos" + SyncButton (/sync/payments/stream, invalida ['payments'])

4 SummaryCard: Total, Autorizados, Reembolsados, Estornados

Última sync: MAX(sincronizado_em)

Filtros (chips + inputs):

Status (multi-select: authorized → "Autorizado", refunded → "Reembolsado", partially-refunded → "Parcial. reembolsado", reversed → "Estornado", cancelled → "Cancelado", not-authorized → "Negado", error → "Erro")

Order number (input)

Busca (free text: code, label, order_number)

Data (range em date_paid)

Tabela (50/página):

Coluna	Origem
Código	code (mono)
Tipo	label (ou "Pagamento")
Order	order_number
Status	StatusBadge
Forma	payment_method.name
Parcelas	installments > 1 → "3x R$ 49.99"
Total	amount (R$)
Pago em	date_paid (pt-BR)
(chevron)	linha clicável
Drawer:

code, label, order_number, uid

status + charge_status

Valores: subtotal → desconto → juros → taxa → total → captured → refunded

Parcelamento: installments × installment_amount, interest_rate, monthly_interest_rate, late_payment_fine

Forma: payment_method.name + payment_method.group (sem dados do cartão)

Datas: date_created, date_paid, due_date, late_payment_due_date, date_updated

Botão "Ver pedido" se order_uid existe

sincronizado_em, status_envio

src/components/layout/AppLayout.tsx
Habilitar link "Pagamentos" (ícone CreditCard).

Regras (idênticas a customers/orders)
ON CONFLICT (eskolare_uid) DO UPDATE.

time.sleep(RATE_LIMIT_SLEEP) entre páginas.

Checkpoint só no done.

Erro individual: logger.error + eskolare_log, não aborta lote.

Depends(require_auth).

Logging com rid.

Escrita em lote por página.

Testes
test_payment_sync.py (mock EskolareClient, 2 páginas):

Eventos SSE: starting → started → progress × 2 → done

inseridos=2, erros=0, checkpoint 1×

params incluem ordering=-date_updated e site=seller_slug

full_details NÃO é passado (payments não suporta)

test_payments.py (mock SessionLocal + eskolare_orders, JSON real ORD-3GL98G7-001):

upsert_payment retorna True

code="ORD-3GL98G7-001", amount=Decimal("896.05")

payment_method salvo em JSONB (com name="Mastercard")

funding_instrument NÃO está no INSERT (verificar params do execute)

order_uid linkado via order_number="949294638460-01"

Caso order_number inexistente → order_uid=None + eskolare_log

installments=3, installment_amount=Decimal("49.99") salvos

Tarefas
□ Pré-requisito: Orders funcionando em produção (já OK)
□ Migration: rodar ALTER TABLE no Supabase
□ Backend: payments.py (upsert_payment, listar_payments)
□ Backend: payment_sync.py (_sync_eventos, sync_payments, sync_payments_stream, lookup em lote)
□ Backend: 3 endpoints em eskolare.py
□ Frontend: tipos + Payments.tsx + rota + link no AppLayout
□ Testes: test_payment_sync.py + test_payments.py
□ Testar via curl: curl -N -X POST .../sync/payments/stream
□ Verificar: SELECT COUNT(*) FROM eskolare_payments = count da API; WHERE order_uid IS NULL → 0

## Ações de envio ao Conta Azul (2026-12-10)
- `GET /payments` traz também `customer_name` (do pedido) e `mensagem_erro`. Pagamentos `IGNORADO` ficam ocultos; `?ignorados=true` mostra só eles.
- Envio em massa/individual, ignorar/restaurar e vínculo de contato: ver `SPEC_CONTA_AZUL.md`.
