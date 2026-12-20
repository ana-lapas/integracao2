# SPEC — Tela de Conciliação Eskolare (3 níveis em 1 tela)

## 1. Objetivo
Exibir, em uma única tela, os 3 níveis (payment → batch → transaction) sem
repetição de informação. Row = batch (unidade de ação). Payment = header
colapsável (contexto 1×). Transaction = expand inline (só em divergência).

## 2. Modelo de exibição

- **Row = batch**: `batch_number`, `installment N/M`, `gross`, `commission`,
  `net`, `batch_status`, `conta_azul_baixa_id`, `recon_status` (badge).
- **Header = payment** (colapsável): `code`, `order_number`, `total`,
  `installments`, badge de conciliação geral, botão expandir.
- **Painel lateral** (ao clicar no payment): `customer`, `payment_method`,
  `auth_date`, `due_date`, `soma_batches_gross` vs `total` (divergência).
- **Expand de batch** (só quando `recon_status ≠ OK` ou clique manual):
  as 3 transactions (`sale`, `commission-payable`, `commission-receivable`),
  com `commission-receivable` em cinza "(fora do net)".

## 3. Regra de conciliação (badges)

**Por batch:**
| Condição | Badge |
|---|---|
| `count(tx) = 0` | `SEM_TX` (cinza) |
| `count(tx) ≠ 3` | `TX_INCOMPLETAS` (vermelho) |
| `gross ≠ sale.amount` (±0.01) | `DIVERGENTE_VALOR` (vermelho) |
| `commission ≠ commission-payable.amount` (±0.01) | `DIVERGENTE_TAXA` (vermelho) |
| `net ≠ gross − commission` (±0.01) | `NET_INCONSISTENTE` (vermelho) |
| senão | `OK` (verde) |

**Por payment:**
| Condição | Badge |
|---|---|
| `count(batches) = 0` | `SEM_BATCHES` (cinza) |
| `count(batches) ≠ installments` | `DIVERGENTE_INSTALLMENTS` (vermelho) |
| `sum(gross) ≠ total` (±0.01) | `DIVERGENTE_VALOR` (vermelho) |
| `bool_and(batch_status = 'REVERTED')` | `REVERTIDO` (amarelo, ok) |
| senão | `OK` (verde) |

**Cores:** 🟢 `OK` · 🟡 `REVERTIDO` · 🔴 `DIVERGENTE_*`/`*_INCONSISTENTE` · ⚪ `SEM_*`

## 4. Endpoints (backend)

### 4.1. Lista (alimenta a tela inteira)
GET /api/v1/conciliazione-eskolare/batches
?payment_code=&recon_status=&batch_status=&page=&limit=
→ { results: [{
payment_code, order_number, payment_total, payment_installments,
batch_uid, batch_number, installment,
gross_amount, commission_amount, net_amount,
batch_status, conta_azul_parcela_id, conta_azul_baixa_id,
recon_status
}], total }

text
**1 endpoint, agrupa por `payment_code` no front.** Sem query por linha.

### 4.2. Contexto do payment (painel lateral, lazy)
GET /api/v1/conciliazione-eskolare/payments/{payment_code}
→ { code, order_number, customer_name, customer_cpf, payment_method,
total, installments, auth_date, due_date,
batches_sum_gross, batches_sum_net, divergencia_valor }

text

### 4.3. Transactions do batch (expand, lazy)
GET /api/v1/conciliazione-eskolare/batches/{batch_uid}/transactions
→ { results: [{ eskolare_uid, event, event_display, type,
amount, status, date, release_period, cleared }] }

text

## 5. SQL — view única

```sql
CREATE OR REPLACE VIEW vw_conciliazione_eskolare AS
SELECT
    p.code AS payment_code, p.order_number,
    p.total AS payment_total, p.installments AS payment_installments,
    b.eskolare_uid AS batch_uid, b.batch_number, b.installment,
    b.gross_amount, b.commission_amount, b.net_amount,
    b.batch_status, b.conta_azul_parcela_id, b.conta_azul_baixa_id,
    CASE
        WHEN COUNT(t.id) = 0 THEN 'SEM_TX'
        WHEN COUNT(t.id) <> 3 THEN 'TX_INCOMPLETAS'
        WHEN ABS(b.gross_amount - COALESCE(MAX(CASE WHEN t.event='sale' AND t.type='credit' THEN t.amount END),0)) > 0.01 THEN 'DIVERGENTE_VALOR'
        WHEN ABS(b.commission_amount - COALESCE(MAX(CASE WHEN t.event='commission-payable' AND t.type='debit' THEN t.amount END),0)) > 0.01 THEN 'DIVERGENTE_TAXA'
        WHEN ABS(b.net_amount - (b.gross_amount - b.commission_amount)) > 0.01 THEN 'NET_INCONSISTENTE'
        ELSE 'OK'
    END AS recon_status
FROM eskolare_payments p
JOIN eskolare_batches b ON b.payment_uid = p.eskolare_uid
LEFT JOIN eskolare_transactions t ON t.batch_uid = b.eskolare_uid
GROUP BY p.id, b.id;
6. Backend — funções necessárias
python
# services/conciliazione_eskolare.py

def list_batches(payment_code=None, recon_status=None,
                 batch_status=None, page=1, limit=50) -> dict:
    """Lista batches com contexto de payment, agrupáveis por payment_code."""

def get_payment_context(payment_code: str) -> dict:
    """Contexto do payment + divergência (soma batches vs total)."""

def get_batch_transactions(batch_uid: str) -> list:
    """As 3 transactions do batch (sale, commission-payable, commission-receivable)."""

def _compute_payment_recon(payment_code: str) -> str:
    """Deriva badge do payment (OK/REVERTIDO/DIVERGENTE_*)."""
Regras:

list_batches usa a view vw_conciliazione_eskolare (1 query, sem N+1).

get_payment_context calcula divergencia_valor = batches_sum_gross - total e retorna o número (o front decide se mostra ±0.01 como ok).

get_batch_transactions é 1 query simples por batch_uid.

Todos com @cached(60s) no Redis (a tela é read-heavy; sync roda a cada 5min).

7. Frontend — componentes
text
/ConciliazioneEskolare
  ├─ <Filtros>: busca, recon_status ▼, batch_status ▼, período
  ├─ <PaymentGroup> (por payment_code, colapsável)
  │    ├─ <PaymentHeader>: code, order_number, total, installments, badge geral
  │    └─ <BatchRow> (×N)
  │         ├─ batch_number, N/M, gross, commission, net, batch_status, CA, badge
  │         └─ <BatchExpand> (só se badge ≠ OK ou clique): 3 transactions
  └─ <PaymentSidePanel> (ao clicar no header): customer, datas, divergência
Estado:

expandedPayments: Set<string> (quais payments abertos)

expandedBatches: Set<string> (quais batches expandidos — default: os com recon ≠ OK)

selectedPayment: string | null (painel lateral)

8. Anti-repetição (regras)
payment.total aparece só no header (nunca em batch).

customer_*, auth_date, due_date, payment_method só no painel lateral.

commission-receivable aparece só no expand, em cinza "(fora do net)".

installment como N/M (derivado: batch.installment / payment.installments).

Badge por batch + badge por payment — não repetir status individual de tx na row.

