# CLAUDE.md — Conciliação Financeira Escolar

> Contexto operacional. Leia ANTES de qualquer implementação.
## 0. Índice

- `CLAUDE.md` (este): visão geral, status, regras invioláveis, próximos passos
- `SPEC_CUSTOMERS.md`: spec de customers (concluído)
- `SPEC_ORDERS.md`: spec de orders (concluído)
- `SPEC_PAYMENTS.md`: spec de payments (concluído)
- `SPEC_CONTA_AZUL.md`: spec de integração com o Conta Azul (em andamento)
- `DATABASE.md`: schema completo, DDL, regras de modelagem
- `API_REFERENCE.md`: endpoints (Eskolare, Conta Azul, FastAPI)
- `CONTEXTO_HISTORICO.md`: decisões passadas, bugs, armadilhas

**Leitura**: `CLAUDE.md` primeiro. Tarefa de Conta Azul → `SPEC_CONTA_AZUL.md`. SQL/schema → `DATABASE.md`.
---

## 1. Visão geral

Plataforma de conciliação financeira para uma escola. Integra 3 sistemas:

- **Sophia** (ERP escolar): lançamentos, alunos, responsáveis
- **Eskolare** (marketplace): pedidos (orders) e pagamentos (payments)
- **Conta Azul** (ERP financeiro): destino das receitas

Objetivo: eliminar o trabalho manual de lançar pagamentos no Conta Azul. O diretor vê no dashboard o que foi sincronizado, o que falhou e o que precisa de ajuste manual.

**Código**: React + FastAPI, comentado, sucinto, DRY, SOLID, seguro.

**Stack**: FastAPI + SQLAlchemy + PostgreSQL (Supabase) | React + Vite + TS + TanStack Query | Supabase Auth (JWT) | Railway (US$ 5/mês) + GitHub Actions (cron 3×/dia).


---

## 2. Status

### ✅ Pronto

**Backend fundação**: `EskolareClient` (Bearer + retry + paginação + testes), `EskolareSettings`, `check_eskolare.py`.

**Customers**: 100% (backend + frontend + SSE + aba). Sync: 296 customers, 0 duplicatas.

**Orders**: 100% (backend + frontend + SSE + aba). Sync: 593 orders, 0 duplicatas.

**Payments**: 100% (backend + frontend + SSE + aba). Sync: 639 payments, 0 duplicatas, `order_uid IS NULL` = 0, sem dados de cartão.

**Infra**: `docker-compose.yml`, `.env` separados, schema completo, `app/core/logging.py` + middleware de `request-id`.

### 🚧 Em andamento — Integração Conta Azul

Spec em `SPEC_CONTA_AZUL.md`. Arquivos de referência na raiz: `conta_azul_v1.py` e `conta_azul_receitas_v1.py` (projeto antigo Streamlit).

- [x] Criar `SPEC_CONTA_AZUL.md`
- [x] Backend: migrar OAuth e funções base do CA para `app/services/conta_azul/`
- [x] Backend: `sync.py` (SSE + 1 receita com N parcelas em aberto por payment)
- [x] Backend: endpoints (status, connect-url, callback, sync/stream, sync)
- [x] Backend: flag `CONTA_AZUL_DRY_RUN` para testar payloads sem gravar no CA real
- [x] Frontend: botão "Sincronizar Conta Azul" e status da conexão no Dashboard (`FluxoCard`); conexão em Configurações (`ConexaoContaAzul`)
- [x] Testes: `test_auth.py`, `test_receitas.py`, `test_conta_azul_sync.py`
- [x] Ambientes do CA (`CONTA_AZUL_ENV`): credencial e tabelas `_dev` isoladas da produção
- [x] Produtos (`/products`): sync + mapeamento produto → categoria do CA
- [x] Configurações (`/settings`): conta e categoria padrão, sync de categorias
- [x] Pagamentos: envio em massa/individual, ignorar/restaurar e vínculo manual de contato
- [x] Identidades (`/identities`): união de cadastros confirmada pelo usuário
- [x] Envio real verificado na conta de teste com dados fictícios (receita, parcelas em aberto, recuperação)
- [x] Transações da Eskolare + baixa automática quando a parcela é sacada (`docs/INTEGRACAO-ESKOLARE.md`)
- [x] Tela Conciliação (`/conciliacao`): pagamento → parcela → transações (`services/conciliacao_eskolare.py`)
- [x] Conciliação: coluna Conta Azul + Enviar / Dar baixa / Reenviar / Recriar entrada (`services/conciliacao_acoes.py`, RN-16/17)
- [ ] Envio dos pedidos reais à conta de teste e conferência
- [ ] Virada para produção

### 📋 Pendente

- [x] Cron da conciliação (`app/cron/conciliacao.py`, Railway `0 9,21 * * *`; ver `docs/INTEGRACAO-ESKOLARE.md`)
- Alerta por email das falhas do cron
- Deploy Railway
- (Fase 2) Conciliação de `payment_match` (Sophia) com `eskolare_orders` (Eskolare)

---
## 3. Arquitetura do backend

```
backend/app/
├── integrations/eskolare/
│ ├── client.py
│ ├── settings.py
│ ├── exceptions.py
│ ├── utils.py
│ ├── customers.py
│ ├── customer_sync.py
│ ├── orders.py
│ ├── order_sync.py
│ ├── payments.py
│ ├── payment_sync.py
│ └── test_.py
├── services/conta_azul/ # NOVO (migração do Streamlit)
│ ├── init.py
│ ├── auth.py # OAuth, criptografia, get_valid_access_token
│ ├── receitas.py # criar_evento_financeiro, recuperar_receita
│ ├── contatos.py # contato no CA a partir da identidade confirmada
│ ├── baixas.py # POST/GET da baixa (só o worker usa)
│ ├── sync.py # orquestrador (payments/orders -> entradas em aberto)
│ └── test.py
├── api/v1/eskolare.py
├── api/v1/conta_azul.py # NOVO (endpoints do CA)
├── api/v1/conciliacao.py # conciliação Eskolare (leitura: services/conciliacao_eskolare.py; ações: services/conciliacao_acoes.py)
├── api/v1/internal.py # disparo manual do cron (X-Cron-Secret)
├── cron/conciliacao.py # cron: syncs → envio → baixas (reusa as funções da tela; registra em cron_runs)
├── core/security.py
└── database.py
```

**Princípios**: `client.py` (HTTP), `receitas.py` (SQL/API CA), `sync.py` (orquestra), `api/v1/*.py` (expõe). Repositórios usam `with SessionLocal()`. Endpoints usam `Depends(require_auth)`.

---

## 4. Regras invioláveis

> **Regras de negócio do envio ao Conta Azul (RN-01 a RN-15)**: fonte única em `backend/app/services/conta_azul/__init__.py`. O código cita o número em cada ponto. Mudou a regra → altere lá, procure o número e ajuste os testes.

### Segurança
- **NUNCA** expor `ESKOLARE_INTEGRATION_BEARER_TOKEN`, `SUPABASE_JWT_SECRET`, `CLIENT_SECRET`, `service_role` key no frontend
- **NUNCA** commitar `.env` (só `.env.example`)
- OAuth Conta Azul: `redirect_uri` **byte-a-byte** igual ao painel
- **NUNCA** renomear variáveis de fluxos que já estão funcionando corretamente

### Idempotência
- Todo `INSERT` em `eskolare_*`: `ON CONFLICT (eskolare_uid) DO UPDATE`
- Rodar sync 2×: **0 duplicatas**
- Checkpoint só avança no fim do sync
- `ON CONFLICT` garante "atualiza, não duplica"

### Match de dados e Separação de Fluxos
- **Nunca** unir pessoas automaticamente: o sistema sugere (nome, e-mail, CPF) e o **usuário confirma** na tela Identidades. CPF serve só para sugerir e para achar o contato de uma identidade já confirmada.
- **Sempre** usar `eskolare_uid` como chave
- **`eskolare_orders`**: `customer_uid` fica NULL (API não retorna). Aluno fica em `groups` (JSONB).
- **`eskolare_payments`**: `order_uid` linkado via `order_number`. Cartão (`funding_instrument`) NUNCA é salvo.
- **Separação Sophia vs Eskolare**: A tabela `payment_match` e `sophia_lancamento` são do fluxo Sophia. O sync do CA para o Eskolare lê **apenas** `eskolare_orders` e `eskolare_payments`. Não misturar as queries.
- **Ambientes do Conta Azul**: em SQL, sempre `tabela("...")` (`services/conta_azul/settings.py`) para `conta_azul_config`, `conta_azul_contato`, `mapeamento_categorias`, `eskolare_products` e `identidade_contato_ca`. Nunca o nome fixo: gravaria IDs da conta de teste na produção.
- **Categoria no CA**: vem de `eskolare_products` (uid → título → padrão), nunca do mapeamento do Sophia.
- **Contato no CA**: vem da identidade confirmada (`services/identidade.py` → `conta_azul/contatos.py`). Sem identidade, o pedido não é enviado. CPF recusado pelo CA: **nunca** recriar o contato sem CPF (duplicaria).
- **Baixa só quando o dinheiro cai** (RN-02/RN-14): o envio só cria as entradas em aberto. A baixa é do worker (`services/baixas`; o botão da conciliação só enfileira e chama o mesmo `processar_job`, RN-16), parcela a parcela, quando a Eskolare **saca** (nunca `available`), com bruto = parcela no CA e taxa = comissão + antecipação. Nenhum outro código pode dar baixa (há teste). Fluxo completo: `docs/INTEGRACAO-ESKOLARE.md`.
- **POST no CA nunca é repetido às cegas** (5xx/timeout → `ResultadoIncertoError`); a próxima tentativa consulta antes (`recuperar_receita`).
- **Teste × produção**: pedidos são únicos. `conta_azul_ambiente` trava o envio a outra conta até rodar `migrations/virada_producao.sql`.
- **Conferência de clientes** (`integrations/eskolare/conferencia.py`): só leitura, só informativa. Lê `student_responsible` e `conta_azul_contato` (esta sem `tabela()`, de propósito: só o nome). Nunca usar no sync.
- **`status_envio = 'IGNORADO'`**: nunca enviar. Order com todos os payments ignorados não gera receita.
- **Conta Azul `DRY_RUN`**: Se `CONTA_AZUL_DRY_RUN=true`, `criar_evento_financeiro` apenas loga o payload e retorna IDs falsos, sem chamar a API.

### Frontend
- Frontend **só** chama FastAPI. Nunca `api.eskolare.com` nem `api-v2.contaazul.com`
- **Estilo**: Tailwind v4 **sem preflight**; tema (fonte Figtree, neutros quentes, animações) em `index.css`, classes comuns em `lib/estilos.ts`, componentes em `components/ui.tsx`. Ícones: `lucide-react`. Animação só em CSS, respeitando "reduzir movimento".
- **Cor por sistema** (`lib/sistemas.ts` + `<SeloSistema>`): Eskolare azul, Sophia violeta, Conta Azul verde. Sempre ícone + nome. Violeta é só do Sophia.
- **Badges**: só `<Badge tom>` (tons em `lib/tons.ts`, contraste ≥ 4,5:1). **Números** comparáveis (R$, CPF, datas, códigos): `ui.num`.
- **Listas**: `<Tabela>` (cabeçalho fixo), `<BarraFiltros>` + `<FaixaKpis>` (os números são os filtros), `<EsqueletoTabela>` no carregamento. Sem "Carregando…" genérico.
- **Ambiente** (simulação/teste/produção) fica no `<Topo>`, visível em todas as telas.
- **Botões de sync (padrão obrigatório)**, em `components/BotoesSync.tsx`: `BotaoBaixar` (⬇️ azul, "Sincronizar Eskolare") e `BotaoEnviar` (⬆️ verde, "Enviar para Conta Azul"). Nunca criar outro.
- **Ações de linha**: `AcoesLinha` (ícones no hover). **Feedback**: toast (`sonner`) em toda ação de sucesso ou erro.
- React usa `invalidateQueries` (não `st.rerun()`)
- **Nunca** rebuildar frontend para trocar `VITE_*` — `entrypoint.sh` gera `env-config.js` em runtime

### Observabilidade e performance
- **Logging**: módulos só fazem `logging.getLogger(__name__)`. Configuração única em `app/core/logging.py`. Nunca `print`.
- **Logs com `rid`**: O front envia `X-Request-ID`, aparece nos logs do backend e no painel 🐞.
- **Cron** (`app/cron/conciliacao.py`): só orquestra; nunca reimplementa regra nem chama HTTP do próprio backend. Kill switch `CRON_ENABLED=false`; segredo do disparo manual em `CRON_SECRET` (nunca logar).
- **Operação longa = SSE com progresso** (`useSyncStreamMutation` + `<Progresso>`). Endpoint bloqueante só para cron/CLI.
- **Escrita em lote**: 1 transação por página. Nunca commit por linha.

---

## 6. O que NÃO fazer (armadilhas)

- **Não** passar `/api/integrations/eskolare/` no `client.get()` — já está no `base_url`.
- **Não** usar `st.rerun()` (Streamlit). React usa `invalidateQueries`.
- **Não** chamar `nginx` direto no `entrypoint.sh` — chamar `/docker-entrypoint.sh nginx`.
- **Não** tentar `customer_uid` no `upsert_order` — a API não retorna `uid` do customer no `List Orders`.
- **Não** usar `student_uid`/`student_name` no MVP — o aluno está em `groups`.
- **Não** salvar `funding_instrument` em `eskolare_payments` nem em `eskolare_transactions` (PCI); nem dados bancários/comprovante do saque.
- **Não** fazer 1 query de `order_uid` por payment — usar `ANY(:order_numbers)`.
- **Não** confundir `amount` com `captured_amount`.
- **Expandir** `installments > 1` em N parcelas no CA: 1 receita por payment autorizado (ver `SPEC_CONTA_AZUL.md`).
- **Não** importar `streamlit`, `pandas`, `SofiaAPI` ou `payment_match` no código novo do Conta Azul.
- **Não** rodar o sync do Conta Azul sem `CONTA_AZUL_DRY_RUN=true` na primeira vez.