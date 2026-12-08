# SPEC_ORDERS.md — Sincronização de Orders

> Substitui `SPEC_CUSTOMERS.md` como foco. Backend e frontend a implementar.

## Objetivo

Ao clicar "Sincronizar Orders":
1. Buscar TODOS os orders da API Eskolare com `full_details=true` (cursor incremental por `date_updated`).
2. Salvar/atualizar em `eskolare_orders` (ON CONFLICT `eskolare_uid`).
3. Exibir progresso em tempo real na UI (barra, SSE).
4. Aba `/orders`: lista + filtros + drill-down de detalhes.
5. Registrar logs estruturados com `rid` (ver `CLAUDE.md` §4).

## Decisões fechadas (não perguntar)

- **Aluno: ignorado no MVP**. `student_uid`/`student_name` ficam **NULL**. O aluno vem em `groups[].enrollment.student` (JSONB `groups`), salvo para uso futuro. Descrição no CA: `{customer_name} | {produto}`.
- **`customer_uid`: NULL**. API não retorna `uid` do customer no `List Orders`. Match futuro por `customer_email`/`customer_cpf` se necessário.
- **`site_slug`**: **seller slug** (`colegio-nossa-senhora-das-gracas-ms`). Salvar `site_subdomain` em coluna nova (`nossasenhoradasgracas-ms`) só para display.
- **`full_details=true`**: obrigatório (sem ele, `groups`, `payments`, `cycle`, `date_authorized` não vêm).
- **`total`, `subtotal_price`, etc**: API retorna **string** (`"94.80"`). Converter para `Decimal` no mapper.
- **`external_id` pode ser `""`**: normalizar `""` → `None`.
- **`cycle` é string** (`"2026"`): converter para `int`.
- **Cursor incremental**: `ordering=-date_updated` + parar quando `date_updated < sync_checkpoint.last_sync_timestamp` (evita reprocessar 593 orders todo dia).

## Migrations necessárias

```sql
ALTER TABLE public.eskolare_orders
  ADD COLUMN IF NOT EXISTS order_group        VARCHAR(50),
  ADD COLUMN IF NOT EXISTS type               VARCHAR(50) DEFAULT 'order',
  ADD COLUMN IF NOT EXISTS legal_entity_type  VARCHAR(50),
  ADD COLUMN IF NOT EXISTS seller             JSONB,
  ADD COLUMN IF NOT EXISTS site_uid           UUID,
  ADD COLUMN IF NOT EXISTS site_subdomain     VARCHAR(100),
  ADD COLUMN IF NOT EXISTS subtotal_price     NUMERIC(12,2),
  ADD COLUMN IF NOT EXISTS discount_amount    NUMERIC(12,2),
  ADD COLUMN IF NOT EXISTS interest_amount    NUMERIC(12,2),
  ADD COLUMN IF NOT EXISTS tax_amount         NUMERIC(12,2),
  ADD COLUMN IF NOT EXISTS addition_amount    NUMERIC(12,2),
  ADD COLUMN IF NOT EXISTS invoiced_amount    NUMERIC(12,2),
  ADD COLUMN IF NOT EXISTS date_authorized    TIMESTAMPTZ,
  ADD COLUMN IF NOT EXISTS date_invoiced      TIMESTAMPTZ,
  ADD COLUMN IF NOT EXISTS date_delivered     TIMESTAMPTZ,
  ADD COLUMN IF NOT EXISTS customer_email     TEXT,
  ADD COLUMN IF NOT EXISTS customer_external_id TEXT,
  ADD COLUMN IF NOT EXISTS customer_phone     TEXT,
  ADD COLUMN IF NOT EXISTS groups             JSONB,
  ADD COLUMN IF NOT EXISTS payments           JSONB,
  ADD COLUMN IF NOT EXISTS billing_address    JSONB,
  ADD COLUMN IF NOT EXISTS shipping           JSONB,
  ADD COLUMN IF NOT EXISTS tags               JSONB,
  ADD COLUMN IF NOT EXISTS is_reverted        BOOLEAN DEFAULT FALSE;

CREATE INDEX IF NOT EXISTS idx_esk_orders_customer_email
  ON public.eskolare_orders (customer_email);
CREATE INDEX IF NOT EXISTS idx_esk_orders_cycle
  ON public.eskolare_orders (cycle);
```

Colunas existentes que ficam **NULL no MVP**: `customer_uid`, `student_uid`, `student_name`. Não dropar — reservadas para fase 2.

## Backend

### `app/integrations/eskolare/orders.py` (novo)

- `upsert_order(raw) -> bool` — valida `uid`; mapper extrai:
  - `customer_name` = `customer.first_name + " " + customer.last_name`
  - `customer_cpf` = `normalizar_cpf(customer.document)`
  - `customer_email`, `customer_phone` = concat `phone_country_code + phone_area_code + phone_number`
  - `cycle` = `int(raw["cycle"])` (string → int)
  - `total` = `Decimal(raw["order_total"])` (string → Decimal)
  - `external_id` = `raw.get("external_id") or None`
  - `groups` = `raw["groups"]` (JSONB completo, onde está o aluno)
  - `payments` = `raw["payments"]` **sanitizado**: `funding_instrument` → null, `customer_ip_address` → null, `payment_gateway_data` → `{}` (dados de cartão/IP nunca são salvos — decisão 2026-12-07)
  - `seller` = `raw["seller"]` (JSONB)
  - `tags` = `raw.get("tags") or []`
  - UPSERT com `ON CONFLICT (eskolare_uid) DO UPDATE`
- `listar_orders(limit, offset, status=None, cycle=None, search=None)` → `{"total": n, "items": [...]}`. `SELECT` parametrizado com colunas específicas (não `SELECT *`), `ORDER BY date_updated DESC`.
- `_log_erro` — reutilizar o helper de `customers.py` (extrair para `utils.py` se ainda não estiver).

### `app/integrations/eskolare/order_sync.py` (novo)

- `_sync_eventos()` — gerador SSE: `starting` → `started{total_estimado}` → `progress{page, total_so_far, total_estimado, inseridos, erros}` por página → `done{total, inseridos, erros, duracao_s}`.
- **`params`**: `{"full_details": "true", "ordering": "-date_updated", "limit": 100, "offset": offset, "site": settings.institution_slug}`. (O SPEC original dizia `seller_slug`; o campo já existente `ESKOLARE_INSTITUTION_SLUG` contém o seller slug e não foi renomeado.)
- **Cursor incremental**: ler `sync_checkpoint.last_sync_timestamp`; parar quando `order.date_updated < last_sync - 5 min` (margem p/ diferença de relógio). O checkpoint gravado é o horário de **início** do sync (não do fim), para não perder orders alteradas durante o sync. A coluna é `timestamp` **sem** fuso, gravada em UTC.
- **Escrita em lote**: 1 transação por página (ver `CLAUDE.md` §4 "Observabilidade"). Fallback linha a linha só se o lote falhar.
- `sync_orders()` (blocking, para cron) e `sync_orders_stream()` (SSE, para UI).
- `MAX_PAGES`, `RATE_LIMIT_SLEEP` idênticos a `customer_sync.py`.

### `app/api/v1/eskolare.py` — 3 endpoints

- `POST /api/v1/eskolare/sync/orders` — blocking (cron/CLI).
- `POST /api/v1/eskolare/sync/orders/stream` — SSE (UI).
- `GET /api/v1/eskolare/orders?limit=50&offset=0&status=&cycle=&search=` — listagem.

Todos com `Depends(require_auth)`.

## Frontend

### `src/types/index.ts`

- `EskolareOrder` (todos os campos: `customer_name`, `customer_email`, `customer_cpf`, `tags`, `seller`, `subtotal_price`, `groups`, `payments`, etc.)
- `OrdersPage`, `SyncProgressEvent`

### `src/hooks/useEskolareSyncStream.ts`

- **Reutilizar** o hook de customers. Só trocar o endpoint. Zero código novo.

### `src/pages/Orders.tsx` (nova) + rota `/orders`

**Topo**:
- `SyncButton` com progresso (`/api/v1/eskolare/sync/orders/stream`, invalida `['orders']`)
- Cards: total, por status (`payment-approved`, `invoiced`, `delivered`, `canceled`, `reversed`)
- Última sync: `MAX(sincronizado_em)` via query

**Filtros** (sempre visíveis):
- **Status**: multi-select traduzido (`order-created` → "Criado", `payment-approved` → "Pagamento aprovado", `invoiced` → "Faturado", `delivered` → "Entregue", `canceled` → "Cancelado", `reversed` → "Estornado", etc.)
- **Ciclo**: input numérico (2026)
- **Busca**: free text (`order_number` ou `customer_name`)
- **Data**: range em `date_created`

**Tabela** (50 por página):

| Coluna | Origem |
|---|---|
| Número | `order_number` |
| Cliente | `customer_name` |
| CPF | `customer_cpf` (formatado) |
| Alunos | `groups.length` → "2 alunos" |
| Status | badge colorido (`payment-approved`=verde, `invoiced`=azul, `canceled`=cinza, `reversed`=vermelho, etc.) |
| Total | `total` (R$) |
| Atualizado | `date_updated` (pt-BR) |
| Ações | botão "Detalhes" |

**Detalhe (drawer ao clicar "Detalhes")**:
- **Customer**: nome, email, CPF, telefone
- **Alunos** (de `groups[].enrollment.student`): nome + série (`groups[].enrollment.showcase.grade`)
- **Produtos** (de `groups[].lines`): título, quantidade, valor unitário, aluno
- **Pagamentos** (de `payments[]`): método (`payment_method.name`), parcelas, status, `auth_date`
- **Breakdown**: subtotal → desconto → juros → taxa → **total**
- **Tags**: badges
- **Metadados**: `order_group`, `external_id`, `type`, `is_reverted`, `seller.display_name`, `cycle`
- **Sincronização**: `sincronizado_em`, `status_envio` (futuro: enviado ao CA)

**Estado vazio**: "Nenhum order sincronizado. Clique em Sincronizar Orders."

### `src/components/NavBar.tsx`

- Adicionar link "Orders" (Dashboard | Customers | Orders).

## Regras (idênticas a customers)

- Idempotência: `ON CONFLICT (eskolare_uid) DO UPDATE`.
- Rate limit: `time.sleep(RATE_LIMIT_SLEEP)` entre páginas.
- Checkpoint: só no `done`.
- Erro individual: `logger.error` + `eskolare_log`, não aborta o lote.
- Auth: `Depends(require_auth)`.
- **Logging com `rid`** (ver `CLAUDE.md` §4).

## Testes

- `test_order_sync.py` (mock `EskolareClient` com 2 páginas, 1 order por página). Asserta: sequência de eventos, `inseridos=2`, checkpoint chamado 1×, `full_details=true` e `site=<institution_slug>` nos params.
- `test_orders.py` (mock `SessionLocal`): `upsert_order` com o JSON real (order `968638755991-01`), valida `customer_name="Joice Monique Santos Pereira de Souza"`, `cycle=2026` (int), `total=Decimal("94.80")`, `groups` salvo como JSONB.

## Tarefas

- [x] **Migration**: rodar o `ALTER TABLE` acima no Supabase
- [x] **Backend**: `orders.py` (`upsert_order`, `listar_orders`)
- [x] **Backend**: `order_sync.py` (`_sync_eventos`, `sync_orders`, `sync_orders_stream`)
- [x] **Backend**: 3 endpoints em `eskolare.py`
- [x] **Frontend**: tipos + `Orders.tsx` + rota + `NavBar`
- [x] **Testes**: `test_order_sync.py` + `test_orders.py`
- [ ] **Testar via curl**: `curl -N -X POST .../sync/orders/stream`
- [x] **Verificar**: `SELECT COUNT(*) FROM eskolare_orders` bate com o `count` da API (593)

## Verificação manual (usuário)

1. `curl -N -X POST -H "Authorization: Bearer $JWT" localhost:8000/api/v1/eskolare/sync/orders/stream` → eventos SSE
2. Abrir `/orders` no frontend → clicar "Sincronizar Orders" → barra de progresso
3. `SELECT COUNT(*) FROM eskolare_orders` → 593
4. `SELECT * FROM eskolare_orders WHERE cycle = 2026 LIMIT 5` → dados reais
5. Rodar de novo → **0 duplicatas** (idempotência)

## Fora de escopo

- Aba de payments (fase seguinte).
- Envio para o Conta Azul (fase seguinte).
- Popular `customer_uid` / `student_uid` (fase 2, se necessário).