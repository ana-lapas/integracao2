# CLAUDE.md — Conciliação Financeira Escolar

> Contexto operacional. Leia ANTES de qualquer implementação.

## 0. Índice

- `CLAUDE.md` (este): visão geral, status, regras invioláveis, próximos passos
- `SPEC_CUSTOMERS.md`: spec de customers (concluído)
- `SPEC_ORDERS.md`: spec de orders (concluído)
- `SPEC_PAYMENTS.md`: spec de payments (em andamento)
- `DATABASE.md`: schema completo, DDL, regras de modelagem
- `API_REFERENCE.md`: endpoints (Eskolare, Conta Azul, FastAPI)
- `CONTEXTO_HISTORICO.md`: decisões passadas, bugs, armadilhas

**Leitura**: `CLAUDE.md` primeiro. Tarefa de payments → `SPEC_PAYMENTS.md`. SQL/schema → `DATABASE.md`. Integração externa → `API_REFERENCE.md`. Histórico → `CONTEXTO_HISTORICO.md`.

---

## 1. Visão geral

Plataforma de conciliação financeira para uma escola. Integra 3 sistemas:

- **Sophia** (ERP escolar): lançamentos, alunos, responsáveis
- **Eskolare** (marketplace): pedidos (orders) e pagamentos (payments)
- **Conta Azul** (ERP financeiro): destino das receitas e baixas

Objetivo: eliminar o trabalho manual de lançar pagamentos no Conta Azul. O diretor vê no dashboard o que foi sincronizado, o que falhou e o que precisa de ajuste manual.

**Código**: React + FastAPI, comentado, sucinto, DRY, SOLID, seguro.

**Stack**: FastAPI + SQLAlchemy + PostgreSQL (Supabase) | React + Vite + TS + TanStack Query | Supabase Auth (JWT) | Railway (US$ 5/mês) + GitHub Actions (cron 3×/dia).

---

## 2. Status

### ✅ Pronto

**Backend fundação**: `EskolareClient` (Bearer + retry + paginação + 7 testes), `EskolareSettings`, `check_eskolare.py`

**Customers**: 100% (backend + frontend + SSE + aba). Sync: 296 customers, 0 duplicatas.

**Orders**: 100% (backend + frontend + SSE + aba + testes). Sync real 2×: 593 orders, completo 73s / incremental 13s, 0 duplicatas.

**Infra**: `docker-compose.yml`, `.env` separados, schema completo (`eskolare_*` + `sync_checkpoint`), `app/core/logging.py` + middleware de `request-id`.

**Payments**: 100% (backend + frontend + SSE + aba + botão no Dashboard + testes). Spec em `SPEC_PAYMENTS.md`. Sync real 2×: 639 payments (= `count` da API), completo 21s / incremental 3s, 0 duplicatas, `order_uid IS NULL` = 0, nenhum dado de cartão no banco.

- [x] Migration: `ALTER TABLE eskolare_payments ADD COLUMN ...` (ver `SPEC_PAYMENTS.md`)
- [x] Backend: `payments.py` (UPSERT + `listar_payments`)
- [x] Backend: `payment_sync.py` (SSE + cursor incremental + lookup `order_uid` em lote)
- [x] Backend: 3 endpoints (`POST /sync/payments`, `POST /sync/payments/stream`, `GET /eskolare/payments`)
- [x] Frontend: `Payments.tsx` + rota `/payments` + aba no `NavBar` (não existe `AppLayout`)
- [x] Testes: `test_payment_sync.py` + `test_payments.py` (fixture `payment_ORD-55QW8FG-001.json`: valores reais, cartão/IP fictícios)
- [x] Verificação: `SELECT COUNT(*) FROM eskolare_payments` = 639 = `count` da API; `WHERE order_uid IS NULL` → 0

### 📋 Pendente

- Integração Conta Azul (receitas + baixas a partir de `eskolare_orders` + `eskolare_payments`)
- Cron GitHub Actions + alerta por email
- Deploy Railway
- **(Fase 2, opcional)** Popular `customer_uid` / `student_uid` em orders
- **(Fase 2, opcional)** Expandir `installments > 1` em N parcelas no CA
---
## 3. Arquitetura do backend

```
backend/app/
├── integrations/eskolare/
│   ├── client.py
│   ├── settings.py
│   ├── exceptions.py
│   ├── utils.py
│   ├── customers.py
│   ├── customer_sync.py
│   ├── orders.py              # repo (UPSERT + listar)
│   ├── order_sync.py          # orquestrador (SSE + cursor)
│   ├── payments.py            # (a criar)
│   ├── payment_sync.py        # (a criar)
│   └── test_*.py
├── api/v1/eskolare.py
├── core/security.py
└── database.py
```

**Princípios**: `client.py` (HTTP), `customers.py` (SQL), `customer_sync.py` (orquestra), `api/v1/eskolare.py` (expõe). Repositórios usam `with SessionLocal()` (autossuficientes, reutilizáveis em CLI/cron). Endpoints usam `Depends(require_auth)`.
- **`sync_payments`**: `order_uid` populado via lookup `order_number` → `eskolare_orders.eskolare_uid`. Se order não existe → **NULL** + log `payment_order_nao_encontrado`. Lookup em lote por página (`WHERE order_number = ANY(:order_numbers)`), não 1 por payment.
- **`sync_payments`**: `funding_instrument` (dados do cartão: `holder`, `first_digits`, `last_digits`, `exp_month`, `exp_year`) **NÃO é salvo** (PCI). Salvar só `payment_method` (JSONB com `name`, `group`, `brand`).
- **`sync_payments`**: parcelamento **salvo completo** (`installments`, `installment_amount`, `interest_rate`, `monthly_interest_rate`, `late_payment_fine`). Expansão em N parcelas no CA fica para fase CA.
- **`sync_payments`**: `amount` = `total` da API; `date_paid` = `auth_date` da API. Não confundir com `captured_amount` (que pode ser < `total` em `partially-charged`).
---

## 4. Regras invioláveis

### Segurança
- **NUNCA** expor `ESKOLARE_INTEGRATION_BEARER_TOKEN`, `SUPABASE_JWT_SECRET`, `CLIENT_SECRET`, `service_role` key no frontend
- **NUNCA** commitar `.env` (só `.env.example`)
- OAuth Conta Azul: `redirect_uri` **byte-a-byte** igual ao painel
- **NUNCA** renomear variaveis de fluxos que ja estão funcionando corretamente

### Idempotência
- Todo `INSERT` em `eskolare_*`: `ON CONFLICT (eskolare_uid) DO UPDATE`
- Rodar sync 2×: **0 duplicatas**
- Checkpoint só avança no fim do sync
- `ON CONFLICT` garante "atualiza, não duplica"

### Match de dados
- **Nunca** match por CPF (responsáveis podem não ter CPF)
- **Nunca** usar `responsavel_financeiro=true` (inválido no Eskolare)
- **Sempre** usar `eskolare_uid` como chave
- **`sync_students`**: `List Students` não traz `site_profile`. O vínculo customer ↔ student só vem via `GET accounts/customers/{uid}/students/` (N+1, ~296 requests)
- **`sync_orders`**: o `customer` **vem embutido** (`first_name`, `last_name`, `email`, `document`), **sem `uid`**. `customer_uid` fica NULL. O aluno vem em `groups[].enrollment.student` (com `full_details=true`), **N alunos por order**. `student_uid`/`student_name` ficam NULL no MVP — o aluno fica em `groups` (JSONB) para uso futuro

### Frontend
- Frontend **só** chama FastAPI. Nunca `api.eskolare.com` nem `api-v2.contaazul.com`
- React usa `invalidateQueries` (não `st.rerun()`)
- **Nunca** rebuildar frontend para trocar `VITE_*` — `entrypoint.sh` gera `env-config.js` em runtime

### Observabilidade e performance
- **Logging**: módulos só fazem `logging.getLogger(__name__)`. A configuração é **única**, em `app/core/logging.py` (`setup_logging()` no topo do `main.py`; nível via `LOG_LEVEL`). Sem ela todo `logger.info` some. Nunca `print`.
- Toda request é logada na **chegada** e na **resposta** (middleware em `main.py`) com `rid`. O front envia `X-Request-ID` (`novoRid()` em `lib/logger.ts`, usado por `api.ts` e pelo hook SSE): o mesmo `rid` aparece no painel 🐞 e em `docker logs backend-backend-1`.
- **Operação longa disparada pela UI = SSE com progresso** (`useSyncStreamMutation` + `SyncButton progress`). Endpoint bloqueante (`POST /sync/customers`) só para cron/CLI.
- **Escrita em lote**: 1 transação por página (`session.execute(sql, lista_de_params)`), com fallback linha a linha só se o lote falhar. Nunca commit por linha: o banco é remoto (~250 ms por round-trip) e commit por linha deixou o sync de 296 customers em ~3,5 min (em lote: ~10 s).

---

## 6. O que NÃO fazer (armadilhas)

- **Não** passar `/api/integrations/eskolare/` no `client.get()` — já está no `base_url`.
- **Não** usar `st.rerun()` (Streamlit). React usa `invalidateQueries`.
- **Não** chamar `nginx` direto no `entrypoint.sh` — chamar `/docker-entrypoint.sh nginx`.
- **Não** tentar `customer_uid` no `upsert_order` — a API não retorna `uid` do customer no `List Orders`. Coluna fica NULL.
- **Não** usar `student_uid`/`student_name` no MVP — o aluno está em `groups[].enrollment.student` (JSONB). Colunas ficam NULL.
- **Não** fazer JOIN com `eskolare_students` no sync de orders — o aluno já vem em `groups`.
- **Não** chamar `customers/{uid}/students/` para pegar o aluno — `full_details=true` já traz em `groups`.
- **Não** esquecer `full_details=true` no `List Orders` — sem ele, `groups`, `payments`, `cycle` e `date_authorized` não vêm.
- **Não** salvar `funding_instrument` em `eskolare_payments` — dados do cartão são descartados (PCI). Coluna não existe no schema.
- **Não** fazer 1 query de `order_uid` por payment — usar `WHERE order_number = ANY(:order_numbers)` por página (1 query para 100 payments).
- **Não** confundir `amount` (total da API) com `captured_amount` (valor realmente pago). Salvar os dois.
- **Não** expandir `installments > 1` em N parcelas no MVP — salvar `installments` + `installment_amount`, expandir só na fase CA.