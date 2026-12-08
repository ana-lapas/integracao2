# SPEC_CONTA_AZUL.md — Envio de receitas e baixas ao Conta Azul

> Fase 4. Depende de SPEC_ORDERS.md e SPEC_PAYMENTS.md (dados já no banco).
> Referência legada (Streamlit): `conta_azul_v1.py`, `conta_azul_receitas_v1.py` na raiz.

## Objetivo
Ao clicar "Sincronizar Conta Azul" no Dashboard:
1. **Passo 1 — Receitas**: cada order elegível de `eskolare_orders` vira 1 conta a receber (1 parcela) no CA.
2. **Passo 2 — Baixas**: cada payment `authorized` de `eskolare_payments` dá baixa na parcela da sua order.
3. Progresso em tempo real (SSE) + status da conexão OAuth no Dashboard.
4. `CONTA_AZUL_DRY_RUN=true` simula tudo sem tocar na API do CA.

## Decisões fechadas (não perguntar)

### Dados (verificados no banco em 2026-12-08)
- Status de order no banco: `delivered` (378), `invoiced` (163), `canceled` (52). **`payment-approved` não ocorre.**
- Elegíveis Passo 1: `status IN ('invoiced','delivered')` **e** `date_created >= CONTA_AZUL_DATA_CORTE`.
  Hoje `DATA_CORTE=2020-01-01` (todo o histórico: 541 orders). Produção: `2026-12-10` — só muda a env.
- Elegíveis Passo 2: `status = 'authorized'` cuja order já tem `conta_azul_parcela_id`.
- Σ `amount` dos payments autorizados = `orders.total` em 540/541 orders → **1 receita por order, N baixas parciais** na mesma parcela (8 orders têm 2 payments: "Parcela 1"/"Parcela 2").
- `installments > 1` (cartão): **não expandir** (MVP). Baixa única de `amount`.
- `amount` = `captured_amount` em 100% dos autorizados. Usar `amount`.

### Fluxo isolado
- Lê **apenas** `eskolare_orders`, `eskolare_payments` e as tabelas de apoio do CA
  (`conta_azul_credentials`, `conta_azul_config`, `conta_azul_contato`, `conta_azul_log`, `mapeamento_categorias`, `oauth_states`).
- **Nunca** lê/escreve `payment_match`, `sophia_lancamento`. Nunca importa `streamlit`, `pandas`, `SofiaAPI`.
- Re-sync do Eskolare já preserva `conta_azul_*`/`status_envio` (garantido em `orders.py`/`payments.py`).

### Contato (cliente no CA)
- Por **nome** (`customer_name` em maiúsculas), cache em `conta_azul_contato` (UNIQUE `nome`). Nunca match por CPF.
- CPF (`customer_cpf`) só é enviado na **criação** do contato; se o CA recusar o doc (400), recria sem doc (comportamento legado).

### Categoria — rateio por item
- Cada linha de `groups[].lines[]`: `product.title` → `obter_categoria_mapeada(title)` (tabela `mapeamento_categorias`).
- Sem mapeamento → `conta_azul_config.categoria` (**mudança vs legado**, que caía em "RECEBIMENTO" do mapeamento).
- Agrupa `line_total` por categoria; **escala proporcionalmente** para a soma bater exatamente com `orders.total`
  (desconto/frete na order). Arredonda em 2 casas; o resíduo de centavos vai para a categoria de maior valor.
- Σ `line_total` = 0 ou sem linhas → rateio único com a categoria padrão.
- O `done` do SSE reporta `sem_mapeamento` (nº de linhas que caíram no fallback) para o diretor ajustar o mapeamento.

### Receita (payload `POST /v1/financeiro/contas-a-receber`, igual ao legado)
| Campo | Origem |
|---|---|
| `data_competencia`, `parcelas[0].data_vencimento` | `date_authorized` (fallback `date_created`) convertido para data em `America/Campo_Grande` |
| `valor`, `detalhe_valor.valor_bruto` | `orders.total` (`multa/juros/desconto/taxa = 0`: total já é líquido) |
| `descricao` | `"{CUSTOMER_NAME} - {order_number} \| {títulos únicos ' + '}"` (≤ 200 chars) `+ " [Ref: ESK-{order_number}]"` |
| `id_cliente` | `obter_ou_criar_contato(customer_name, customer_cpf)` |
| `conta_financeira` | `conta_azul_config.conta_financeira` |
| `rateio` | ver "Categoria" |
- Grava `conta_azul_receita_id` (evento), `conta_azul_parcela_id`, `conta_azul_descricao_enviada`.

### Baixa (payload `POST /v1/financeiro/eventos-financeiros/parcelas/{id}/baixa`, igual ao legado)
| Campo | Origem |
|---|---|
| `data_pagamento` | `date_paid` → data em `America/Campo_Grande` |
| `composicao_valor.valor_bruto` | `amount` (multa/juros/desconto/taxa = 0) |
| `metodo_pagamento` | `payment_method.group`: `pix`→`PIX_PAGAMENTO_INSTANTANEO`, `credit_card`→`CARTAO_CREDITO`, `billing_note`→`BOLETO_BANCARIO`, outro→`OUTRO` *(enums de cartão/boleto a confirmar no 1º envio real)* |
| `observacao` | `"Eskolare {code} ({payment_method.name})"` |
- Grava `conta_azul_baixa_id` = `resp["id"]` (se ausente, loga o body e grava `parcela_id`).

### Máquina de estados (`status_envio`, default `PENDENTE_ENVIO`)
`PENDENTE_ENVIO` → `ENVIANDO` → `ENVIADO` | `ERRO` | `VERIFICAR_MANUAL`
- **Antes** do POST: `ENVIANDO` + `tentativas_envio += 1` (commit). **Depois**: ids + `ENVIADO` (commit). Erro: `ERRO` + `mensagem_erro` (texto técnico completo).
- Linha encontrada em `ENVIANDO` no início do sync (processo morreu entre POST e save):
  - order → `buscar_parcela_por_referencia(contato, vencimento, "ESK-{order_number}")`; achou → recupera ids e marca `ENVIADO`; não achou → volta a `PENDENTE_ENVIO`.
  - payment → `VERIFICAR_MANUAL` (não há busca segura de baixa; evita baixa dupla).
- `ERRO` é re-tentado automaticamente enquanto `tentativas_envio < 5` (`MAX_TENTATIVAS`).
- Exceção à regra "1 commit por página": **1 commit por item** no envio ao CA — cada item tem efeito externo irreversível; perder o id = duplicar no CA.

### Erros
- `ContaAzulAuthError` (refresh inválido / sem credencial): **aborta** o sync, devolve o item em curso para o estado anterior (não conta como erro), SSE `error: "Reconecte o Conta Azul"`.
- 401 em chamada de API: invalida cache, renova token, re-tenta 1×.
- 429/5xx/timeout: retry com backoff (3×). Persistindo: `ERRO` no item e segue o lote.
- Toda resposta não-2xx do CA → `conta_azul_log` (`_log_erro_ca`). Nunca logar tokens.

### DRY_RUN (`CONTA_AZUL_DRY_RUN=true`, default **true** se ausente)
- **Zero** chamadas HTTP ao CA (nem token, nem GET de pessoas). Não exige conexão OAuth.
- `obter_ou_criar_contato` → cache local se existir; senão `DRYRUN-CONTATO-{hash}` (não grava cache).
- `criar_evento_financeiro` / `realizar_baixa` → `logger.info("[DRY_RUN] ...", payload)` e retornam `DRYRUN-{uuid4}`.
- **Não escreve** nada em `eskolare_orders`/`eskolare_payments`/`conta_azul_contato`. Ids falsos ficam em memória
  (`order_uid → parcela fake`) só para o Passo 2 simular as baixas.
- Lê normalmente `mapeamento_categorias`/`conta_azul_config` (valida rateio e config de verdade).
- Todos os eventos SSE levam `dry_run: true`; o botão mostra "🧪 Simulação".

## Variáveis de ambiente (`backend/.env`)
```env
# Conta Azul
CONTA_AZUL_CLIENT_ID=seu_client_id_aqui
CONTA_AZUL_CLIENT_SECRET=seu_client_secret_aqui
CONTA_AZUL_REDIRECT_URI=http://localhost:8000/api/v1/conta-azul/callback
CONTA_AZUL_DRY_RUN=true
CONTA_AZUL_DATA_CORTE=2020-01-01
ENCRYPTION_KEY=...            # já existe; mesma chave do Streamlit (pgcrypto)
```
Com default no código (opcionais no .env): `CONTA_AZUL_AUTH_URL=https://login.contaazul.com/#/oauth/authorize`,
`CONTA_AZUL_TOKEN_URL=https://api-v2.contaazul.com/oauth/token`, `CONTA_AZUL_API_BASE_URL=https://api-v2.contaazul.com`,
`CONTA_AZUL_FRONTEND_URL=http://localhost:5173` (destino do redirect pós-callback).
- Variáveis legadas (`CLIENT_ID`, `CLIENT_SECRET`, `REDIRECT_URI`, `TOKEN_URL`, `AUTHORIZATION_URL `, `API_BASE_URL`) **não são renomeadas nem removidas**; o código novo não as lê.
  ⚠️ `AUTHORIZATION_URL ` no .env tem espaço antes do `=` (por isso o default fica no código).
- ⚠️ `redirect_uri` byte-a-byte igual ao painel do CA. O painel hoje aponta para o Streamlit → cadastrar
  `http://localhost:8000/api/v1/conta-azul/callback` (se o painel aceitar só 1 URI, o Streamlit perde o OAuth — reconectar lá deixa de funcionar).
- `conta_azul_credentials` é **compartilhada** com o Streamlit: mesmo `ENCRYPTION_KEY` e mesmo advisory lock (`hashtext('ca_token_refresh')`) → os dois apps não renovam o token ao mesmo tempo.

## Backend

### Estrutura
```
backend/app/services/conta_azul/
├── __init__.py
├── settings.py      # ContaAzulSettings (pydantic-settings, env_prefix="CONTA_AZUL_")
├── auth.py          # OAuth, criptografia, _get_valid_access_token
├── receitas.py      # HTTP do CA + contato, categoria, receita, baixa
├── sync.py          # orquestrador 2 passes + SSE
├── test_auth.py
├── test_receitas.py
└── test_conta_azul_sync.py
backend/app/api/v1/conta_azul.py
```
HTTP: **`httpx`** (já é dependência; `requests` não está no requirements). Timeout 30 s em toda chamada.

### `settings.py`
`ContaAzulSettings(BaseSettings)`: `client_id: str`, `client_secret: SecretStr`, `redirect_uri: str`, `dry_run: bool = True`,
`data_corte: date`, `auth_url`, `token_url`, `api_base_url`, `frontend_url` (defaults acima),
`encryption_key: SecretStr | None` (alias `ENCRYPTION_KEY`, sem prefixo). Mesmo padrão de `EskolareSettings`.

### `auth.py` — copiar de `conta_azul_v1.py`
| Função legada | Ação |
|---|---|
| `ContaAzulAuthError` | copiar |
| `_encrypt_token`, `_decrypt_token` | copiar (pgcrypto via `engine`) |
| `gerar_e_salvar_state`, `validar_e_consumir_state_no_banco` | copiar; **remover** `CREATE TABLE IF NOT EXISTS` (tabela já existe) |
| `_to_utc`, `_invalidar_cache_token` | copiar (`_to_utc` → reutilizar `como_utc` de `eskolare/utils.py` se equivalente) |
| `_get_credentials`, `_save_credentials` | copiar (SQL idêntico, `id = 1`) |
| `_get_valid_access_token` | copiar; trocar a **recursão** sem limite por loop com até 10 esperas de 2 s → `ContaAzulAuthError` |
| `_refresh_token` | copiar para httpx; **corrigir**: `raise_for_status()` vinha antes do `if not resp.ok` (código morto); 400/401 → `ContaAzulAuthError` |
| `get_authorization_url`, `exchange_code` | copiar; `exchange_code` com timeout e erros tratados |
| `get_credentials` (público) | **não** copiar — substituído por `status_conexao()` que retorna só `{conectado, expires_at, atualizado_em}` (nunca tokens) |
| `atualizar_parcela` | **não** copiar (fora de escopo) |
Config por `ContaAzulSettings` (sem `load_dotenv`/`os.getenv` soltos). Logs sem tokens nem `state` completo.

### `receitas.py` — copiar de `conta_azul_receitas_v1.py`
| Função legada | Ação |
|---|---|
| `_request(method, path, **kw)` | **novo** helper: injeta Bearer, base_url, timeout, retry 401 (1×) e 429/5xx (3×), `_log_erro_ca` em não-2xx. Substitui URLs hardcoded |
| `obter_configuracao` | copiar |
| `_log_erro_ca`, `registrar_log_erro` | fundir em um só `_log_erro_ca` (sessão própria, nunca levanta) |
| `_normalizar_chave`, `_extrair_item_base` | copiar |
| `obter_categoria_mapeada` | copiar; fallback final → `conta_azul_config.categoria` em vez de `obter_uuid_categoria_padrao`; retorna `(uuid, mapeado: bool)` |
| `obter_ou_criar_contato(nome, cpf)` | copiar; corrigir import quebrado (`app.services.cache_sync`); `with SessionLocal()`; branch DRY_RUN |
| `criar_evento_financeiro(...)` | copiar; aceita `rateio: list[dict]` pronto (em vez de `categoria_id` único); remove timers `[TIMER]` e `modo_async`; Decimal→float só na serialização; branch DRY_RUN; retorna `(parcela_id, evento_id)` |
| `realizar_baixa(...)` | copiar; `metodo` vindo do mapeamento; branch DRY_RUN; retorna `baixa_id` |
| `buscar_parcela_por_referencia` | copiar (usado na recuperação de `ENVIANDO`) |
| `traduzir_erro_para_usuario` | copiar (mensagem amigável no SSE; `mensagem_erro` guarda o texto técnico) |
| `montar_rateio(lines, total) -> (rateio, sem_mapeamento)` | **novo** (regra de proporção/centavos acima) |
| `metodo_pagamento_ca(payment_method) -> str` | **novo** (mapa acima) |
| `definir_configuracao`, `listar_contas_financeiras`, `listar_categorias_receita`, `sincronizar_mapeamento_categorias`, `obter_nome_categoria_por_descricao`, `listar_parcelas_evento`, `criar_evento_e_baixar`, `obter_parcela_conta_azul`, `atualizar_parcela_conta_azul`, `obter_uuid_categoria_padrao` | **não** copiar no MVP (config/mapeamento já populados: 1 config, 173 categorias, 248 contatos) |
| `processar_baixa_payment_match`, `_processar_baixa_payment_match_interno`, `_limpar_referencia_ca`, `_erro_parcela_inexistente` | **não** copiar (acoplados a `payment_match`/`sophia_lancamento`) |
Remover imports mortos do legado (`pdb`, `pydoc.text`, `pandas`, `sys`, `os`).

### `sync.py` — orquestrador
- `_recuperar_enviando()` — trata linhas presas em `ENVIANDO` (regra acima). Pulado em DRY_RUN.
- `_orders_elegiveis()` — 1 query: `status IN ('invoiced','delivered') AND date_created >= :data_corte AND conta_azul_parcela_id IS NULL AND (status_envio = 'PENDENTE_ENVIO' OR (status_envio = 'ERRO' AND tentativas_envio < :max))`, `ORDER BY date_created`. Colunas explícitas (inclui `groups`).
- `_payments_elegiveis()` — 1 query com JOIN em `eskolare_orders` (`p.order_uid = o.eskolare_uid`): `p.status = 'authorized' AND p.conta_azul_baixa_id IS NULL AND o.conta_azul_parcela_id IS NOT NULL AND` (mesma regra de status/tentativas). Em DRY_RUN: sem a condição de parcela, usa o mapa em memória.
- `_enviar_order(row)` / `_baixar_payment(row)` — transições de estado + chamadas de `receitas.py`.
- `_sync_eventos()` — `starting` → `started{total_estimado, dry_run}` → `progress{fase, page, total_so_far, total_estimado, inseridos, erros, dry_run}` (a cada 10 itens e no fim de cada fase) → `done{total, inseridos, erros, receitas, baixas, aguardando, sem_mapeamento, dry_run, duracao_s}`.
  Mesmas chaves do Eskolare → `useSyncStreamMutation`/`SyncButton` funcionam sem mudança.
- Lock de execução: `pg_try_advisory_lock(hashtext('ca_sync'))`; ocupado → SSE `error: "Sincronização já em andamento"`.
- `sync_conta_azul()` (bloqueante, cron) e `sync_conta_azul_stream()` (SSE, trata `GeneratorExit` como em `payment_sync.py`). Reutiliza `_sse`/`mensagem_erro` de `eskolare/customer_sync.py`.
- Logger `conta_azul.sync`; linha de log por item com `order_number`/`code`, sem CPF/token.

### `api/v1/conta_azul.py` — prefixo `/api/v1/conta-azul`
| Método | Rota | Auth | Descrição |
|---|---|---|---|
| GET | `/status` | JWT | `{conectado, expires_at, atualizado_em, dry_run, data_corte, config_ok, pendentes:{receitas, baixas}, erros:{receitas, baixas}, verificar_manual}` — não chama o CA |
| GET | `/connect-url` | JWT | `{url}` (gera e salva `state`) |
| GET | `/callback?code&state` | **sem JWT** (redirect do navegador vindo do CA) — protegido pelo `state` de uso único (10 min) | `exchange_code` → **302** para `{FRONTEND_URL}/dashboard?conta_azul=conectado` (ou `=erro`) |
| POST | `/sync/stream` | JWT | SSE (UI) |
| POST | `/sync` | JWT | bloqueante (cron/CLI) |
`Depends(require_auth)` por rota (não no router, por causa do callback). Registrar o router em `main.py`.

## Frontend (Dashboard)
- `src/types/index.ts`: `ContaAzulStatus`.
- `src/hooks/useContaAzulStatus.ts`: `useQuery(['conta-azul-status'])` → `GET /status`.
- `Dashboard.tsx`:
  - Card "Conta Azul": 🟢 Conectado (expira em …) / 🔴 Desconectado + botão **Conectar** (`GET /connect-url` → `window.location.href = url`); badge **🧪 DRY_RUN** quando ativo; pendentes/erros/verificar manual.
  - `SyncButton` "🔄 Sincronizar Conta Azul" via `useSyncStreamMutation('/api/v1/conta-azul/sync/stream', ['conta-azul-status','orders','payments'])`; desabilitado se desconectado **e** não DRY_RUN.
  - Ao voltar com `?conta_azul=conectado|erro`: mensagem + `invalidateQueries(['conta-azul-status'])` + limpar o query param.
- Frontend nunca chama `api-v2.contaazul.com` (só o redirect de login do OAuth, que é navegação).

## Testes
- `test_receitas.py`: `montar_rateio` (1 linha; 3 linhas com desconto → soma == total; centavos residuais; sem linhas → padrão; sem mapeamento conta); `metodo_pagamento_ca`; payloads de receita/baixa (`httpx.MockTransport`); 401 → refresh + retry; 400 no doc → recria sem doc.
- `test_auth.py`: cache válido não toca o banco; lock ocupado → espera limitada → `ContaAzulAuthError`; `_refresh_token` 400 → `ContaAzulAuthError`.
- `test_conta_azul_sync.py`: sequência SSE; order elegível → `ENVIANDO` → `ENVIADO` com ids; erro HTTP → `ERRO` + `tentativas_envio`; `ContaAzulAuthError` aborta sem marcar `ERRO`; payment sem parcela → `aguardando`; **DRY_RUN: 0 chamadas HTTP e 0 UPDATE em `eskolare_*`**; 2 payments da mesma order → 2 baixas na mesma parcela; nenhuma query cita `payment_match`/`sophia_lancamento`.

## Tarefas
- [x] Criar `SPEC_CONTA_AZUL.md`
- [ ] `settings.py` + `auth.py` (+ `test_auth.py`)
- [ ] `receitas.py` (+ `test_receitas.py`)
- [ ] `sync.py` (+ `test_conta_azul_sync.py`)
- [ ] `api/v1/conta_azul.py` + `main.py`
- [ ] Frontend: card de status + botão no Dashboard
- [ ] Cadastrar `redirect_uri` no painel do CA
- [ ] Rodar em DRY_RUN; revisar payloads no log e `sem_mapeamento`
- [ ] Envio real com `DATA_CORTE` restrito a poucos pedidos; conferir no CA; rodar 2× → 0 duplicatas

## Verificação manual
1. `curl -N -X POST -H "Authorization: Bearer $JWT" localhost:8000/api/v1/conta-azul/sync/stream` com DRY_RUN → eventos SSE, `[DRY_RUN]` nos logs, `SELECT COUNT(*) FROM eskolare_orders WHERE status_envio <> 'PENDENTE_ENVIO'` = 0.
2. Conectar pelo Dashboard → `/status.conectado = true`.
3. Real (DRY_RUN=false, corte restrito): receitas/baixas no CA; `conta_azul_parcela_id`/`conta_azul_baixa_id` preenchidos.
4. Rodar de novo → 0 novos envios (idempotência).

## Fora de escopo (fase 2)
- Order cancelada/estornada depois de enviada; payment `refunded` após baixa (estorno no CA).
- Expandir `installments > 1`; taxas do gateway (`taxa`) na baixa.
- Telas de configuração (conta financeira, mapeamento de categorias) e sync de categorias.
- Conciliação Sophia (`payment_match`).
