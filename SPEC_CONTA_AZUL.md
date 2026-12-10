# SPEC_CONTA_AZUL.md — Envio de receitas e baixas ao Conta Azul

> Fase 4. Depende de SPEC_ORDERS.md e SPEC_PAYMENTS.md (dados já no banco).
> Referência legada (Streamlit): `conta_azul_v1.py`, `conta_azul_receitas_v1.py` na raiz.

## Objetivo
Ao clicar "Sincronizar Conta Azul" no Dashboard:
1. **Passo 1 — Receitas**: cada payment `authorized` de uma order elegível vira **1 conta a receber com N parcelas** no CA (N = `installments`).
2. **Passo 2 — Baixas**: cada parcela criada recebe a sua baixa (data = `date_paid` do payment).
3. Progresso em tempo real (SSE) + status da conexão OAuth no Dashboard.
4. `CONTA_AZUL_DRY_RUN=true` simula tudo sem tocar na API do CA.

## Decisões fechadas (não perguntar)

### Dados (verificados no banco em 2026-12-08)
- Status de order no banco: `delivered` (378), `invoiced` (163), `canceled` (52). **`payment-approved` não ocorre.**
- Elegíveis Passo 1: orders com `status IN ('invoiced','delivered')` **e** `date_created >= CONTA_AZUL_DATA_CORTE`.
  Hoje `DATA_CORTE=2020-01-01` (todo o histórico: 541 orders). Produção: `2026-12-10` — só muda a env.
- Σ `amount` dos payments autorizados = `orders.total` em 540/541 orders.
- **1 receita por payment autorizado** (não por order). Fonte: tabela `eskolare_payments` (o JSONB `orders.payments` é snapshot e diverge em 9 casos).
  8 orders têm 2 payments, às vezes com parcelamentos diferentes (ex.: `957839012547-01` = 1x R$919 + 6x R$600) → 2 receitas.
- Order elegível **sem** payment autorizado (1 caso): 1 receita N=1 com `orders.total`, sem `metodo_pagamento`, fica em aberto no CA.
- `amount` = `captured_amount` em 100% dos autorizados. Usar `amount`.

### Parcelamento (`installments > 1`) — expandir no CA
- **1 POST** em `contas-a-receber` com N itens em `condicao_pagamento.parcelas[]` (atômico: cria tudo ou nada).
- N = `installments` (nulo/0 → 1).
- Valor: parcelas 1..N−1 = `installment_amount`; **última = `amount − (N−1)·installment_amount`**
  (em 122/323 payments parcelados `N × installment_amount ≠ amount` por até R$0,06; o ajuste garante soma = receita).
  `installment_amount` nulo → divide `amount` em N com o resíduo na última.
- Vencimento da parcela i = `date_authorized + (i−1) meses` (dia limitado ao último dia do mês). Regra isolada em `_somar_meses`.
- Descrição da parcela i: `"Parcela {i}/{N} - {desc_order}"`.

### Ambientes (`CONTA_AZUL_ENV` = `production` | `development`)
- `conta_azul_credentials` tem 1 linha por `environment` (UNIQUE). Produção = id 1 (compartilhada com o Streamlit); teste = `development`.
- Os UUIDs do CA mudam de uma conta para outra. Fora de produção, `tabela(nome)` (`settings.py`) acrescenta `_dev` a:
  `conta_azul_config`, `conta_azul_contato`, `mapeamento_categorias`, `eskolare_products`, `identidade_contato_ca`.
- DDL: `backend/migrations/2026-12-09_conta_azul_ambientes_produtos.sql` (executado em 2026-12-09).
- `eskolare_orders`/`eskolare_payments` são **únicos**: `conta_azul_ambiente` registra a conta de cada envio e o sync recusa misturar.
  Para passar do teste à produção: `backend/migrations/virada_producao.sql` (guarda cópia e devolve a `PENDENTE_ENVIO`).

### Fluxo isolado
- Lê **apenas** `eskolare_orders`, `eskolare_payments` e as tabelas de apoio do CA
  (`conta_azul_credentials`, `conta_azul_config`, `conta_azul_contato`, `conta_azul_log`, `mapeamento_categorias`, `eskolare_products`, `oauth_states`).
- **Nunca** lê/escreve `payment_match`, `sophia_lancamento`. Nunca importa `streamlit`, `pandas`, `SofiaAPI`.
- Re-sync do Eskolare já preserva `conta_azul_*`/`status_envio` (garantido em `orders.py`/`payments.py`).

### Identidade e contato (cliente no CA)
- `identidade` = pessoa confirmada pelo usuário; `identidade_membro` = registros da Eskolare (`eskolare_uid`) e do Sophia (`sophia_id`) que a formam.
  DDL: `backend/migrations/2026-12-11_identidade.sql`. Sugestões: `services/pessoas.py` (nome/e-mail igual ou parecido, CPF igual).
- Situações: `cpf_diferente` (só revisão individual, com escolha do CPF), `analisar`, `cpf_igual`, `sem_semelhantes`, `confirmada`. Só CPF igual vem pré-marcado.
- E-mails: união de todos os registros. Nome: escolha por pessoa; padrão em `identidade_config` (Sophia/Eskolare). CPF único entre identidades.
- **Sem identidade confirmada o pedido não é enviado** (`aguardando_identidade`/`pulados`; não vira erro).
- `contatos.resolver`: contato definido → usa; CPF idêntico, único e ativo no CA → usa; qualquer outro parecido → `RevisarIdentidadeError`
  (exceto modo `criar`, em que o usuário já viu a lista); nada → cria. Contato existente recebe só e-mails novos e CPF vazio.

### Comportamento real da API (verificado na conta de teste em 2026-12-10)
- `POST /v1/pessoas` com CPF já cadastrado → 400. `PATCH` aceita CPF repetido (checar antes). Campo `email` aceita vários, separados por vírgula.
- `GET /v1/pessoas?emails=` compara o campo inteiro: não acha contato com 2+ e-mails. `busca` acha palavras do nome em qualquer ordem, sem acento.
- `POST /v1/financeiro/contas-a-receber` → 201 com os ids em `condicao_pagamento.parcelas[]`. `referencia_externa` volta em `evento.codigo_referencia`.
- O filtro `referencia_externa` na busca é **ignorado em silêncio**. A busca por `descricao` olha a descrição da **parcela**, não do evento. Intervalo máximo: 365 dias.
- 2ª baixa em parcela quitada → 400. Pessoa com lançamento não pode ser excluída. Limites: 10/s e 600/min (`Retry-After` no 429).

### Categoria — Regra do Item Mais Caro (substitui o rateio por item)
- Varre `groups[].lines[]` e pega a linha com o **maior `line_total`**.
- Produto dessa linha → `eskolare_products` por **uid** → por **título** (`obter_uuid_produto_eskolare`). O mapeamento é feito na tela Produtos.
- `mapeamento_categorias` (herdada do Sophia) serve só como lista local de categorias do CA; não decide a categoria do pedido.
- O mapa é recarregado no início de cada sync.
- Sem mapeamento ou pedido sem linhas → categoria padrão de `conta_azul_config.categoria`.
- O rateio do payload é uma lista única: `[{id_categoria, valor: valor da receita}]` (= `payment.amount`).
- O `done` do SSE reporta `sem_mapeamento` (receitas cuja categoria caiu no fallback).

### Receita (payload `POST /v1/financeiro/contas-a-receber`)
| Campo | Origem |
|---|---|
| `data_competencia` | `date_authorized` (fallback `date_created`) → data em `America/Campo_Grande` |
| `valor` | `payment.amount` (order sem payment: `orders.total`) |
| `descricao` | `desc_order + " [Ref: ESK-{payment.code}]"` |
| `desc_order` | `"{CUSTOMER_NAME} - {order_number} \| {todos os product.title separados por ', '}"`, máx. 200 chars: corta **títulos inteiros** (nunca no meio da palavra) e acrescenta `" (+X itens)"` |
| `observacao` | `"Eskolare {order_number}"` |
| `id_cliente` | `contatos.resolver(identidade)` |
| `referencia_externa` | `ESK-{payment.code}` |
| `conta_financeira` | `conta_azul_config.conta_financeira` |
| `rateio` | ver "Categoria" |
| `condicao_pagamento.parcelas[i]` | `descricao`, `data_vencimento`, `nota`, `conta_financeira`, `metodo_pagamento`, `detalhe_valor{valor_bruto, multa 0, juros 0, desconto 0, taxa 0}` |
- Resposta 201: ids em `condicao_pagamento.parcelas[].id` (fallback `parcelas[].id`). Se vierem menos de N ids →
  `GET /v1/financeiro/eventos-financeiros/{evento_id}/parcelas`.
- `eskolare_orders.conta_azul_parcelas` (JSONB, default `[]`) — 1 objeto por parcela, append + commit **após cada receita criada**:
  `{payment_uid, payment_code, evento_id, parcela_id, numero, total_parcelas, vencimento, valor, metodo, baixa_id}`.
- `conta_azul_receita_id` / `conta_azul_parcela_id` = evento / parcela da **primeira** entrada. `conta_azul_descricao_enviada` = `desc_order`.
- Order fica `ENVIADO` quando todos os seus payments autorizados têm entradas no JSONB. Falha parcial → o retry cria só os payments ausentes.

### Baixa (payload `POST /v1/financeiro/eventos-financeiros/parcelas/{id}/baixa`)
| Campo | Origem |
|---|---|
| (na URL) | `parcela_id` da entrada do JSONB |
| `data_pagamento` | `date_paid` do payment → data em `America/Campo_Grande` |
| `composicao_valor` | `{valor_bruto: valor da parcela, multa 0, juros 0, desconto 0, taxa 0}` |
| `metodo_pagamento` | `payment_method.group`: `pix`→`PIX_PAGAMENTO_INSTANTANEO`, `credit_card`→`CARTAO_CREDITO`, `billing_note`→`BOLETO_BANCARIO`, outro→`OUTRO` |
| `conta_financeira` | `conta_azul_config.conta_financeira` (obrigatório) |
| `observacao` | `"Eskolare {code} ({payment_method.name})"` |
- **Baixa de pedidos parcelados**: para cada entrada do JSONB com `payment_uid` = payment e `baixa_id` nulo:
  1. se já houve tentativa, `GET .../parcelas/{id}/baixa` → se já existe, reaproveita o id (idempotência);
  2. senão `POST .../parcelas/{id}/baixa`;
  3. grava `baixa_id` na entrada (commit).
- Valor da baixa = valor **da própria parcela** (a última inclui o ajuste de centavos).
- No fim: `eskolare_payments.conta_azul_baixa_id` = id da **última** baixa + `status_envio = 'ENVIADO'`.
- Elegíveis Passo 2: payments `authorized` com ao menos 1 entrada no JSONB da order com `baixa_id` nulo.

### Máquina de estados (`status_envio`, default `PENDENTE_ENVIO`)
`PENDENTE_ENVIO` → `ENVIANDO` → `ENVIADO` | `ERRO` | `VERIFICAR_MANUAL`
- **Antes** das chamadas: `ENVIANDO` + `tentativas_envio += 1` (commit). Cada receita/baixa criada é gravada na hora (commit). Fim: `ENVIADO`. Erro: `ERRO` + `mensagem_erro` (texto técnico completo).
- Linha encontrada em `ENVIANDO` no início do sync (processo morreu no meio):
  - order e payment → `PENDENTE_ENVIO`, com a tentativa já contada: o próximo envio consulta o CA antes de criar (`recuperar_receita`, `buscar_baixa`).
  - `VERIFICAR_MANUAL` só quando o CA devolve um número de parcelas diferente do esperado.
- `ERRO` é re-tentado automaticamente enquanto `tentativas_envio < 5` (`MAX_TENTATIVAS`).
- Exceção à regra "1 commit por página": **1 commit por chamada ao CA** — efeito externo irreversível; perder o id = duplicar no CA.

### Envio manual e ignorados
- `POST /sync/bulk` processa só os pagamentos escolhidos, com o mesmo lock, SSE e DRY_RUN. Respeita a data de corte; re-tenta `ERRO` sem limite de tentativas.
- Order enviada em parte volta a `PENDENTE_ENVIO`; só vira `ENVIADO` quando todos os payments autorizados não ignorados têm receita.
- `done.pulados`: `[{code, motivo}]` dos escolhidos que não puderam ir.
- `status_envio = 'IGNORADO'` (só em payments): soft delete, fora das duas fases. Só antes de existir receita; exige sync parado (mesmo lock).
  Grava mesmo em DRY_RUN e vale para os dois ambientes (a tabela é única).
- Order com **todos** os payments ignorados não gera receita (não confundir com "order sem payment autorizado").
- Restaurar → payment em `PENDENTE_ENVIO` e order `ENVIADO` reaberta.

### Erros
- `ContaAzulAuthError` (refresh inválido / sem credencial): **aborta** o sync, devolve o item em curso para o estado anterior (não conta como erro), SSE `error: "Reconecte o Conta Azul"`.
- 401 em chamada de API: invalida cache, renova token, re-tenta 1×.
- 429 ou conexão que não abriu: retry (3×, respeita `Retry-After`). 5xx/timeout: retry só em GET/PATCH; em POST → `ResultadoIncertoError`, `ERRO` no item e consulta na próxima tentativa.
- Toda resposta não-2xx do CA → `conta_azul_log` (`_log_erro_ca`). Nunca logar tokens.

### DRY_RUN (`CONTA_AZUL_DRY_RUN=true`, default **true** se ausente)
- **Zero** chamadas HTTP ao CA (nem token, nem GET de pessoas/baixas). Não exige conexão OAuth.
- `contatos.resolver` → contato já definido na identidade; senão `DRYRUN-CONTATO-{uuid}` (não grava).
- `criar_evento_financeiro` / `realizar_baixa` → `logger.info("[DRY_RUN] ...", payload)` e retornam ids `DRYRUN-{uuid4}`.
- **Não escreve** nada em `eskolare_orders`/`eskolare_payments`/`conta_azul_contato`. As entradas fake do JSONB ficam
  em memória (`order_uid → [entradas]`) só para o Passo 2 simular as baixas.
- Lê normalmente `eskolare_products`/`conta_azul_config` (valida categoria e config de verdade).
- Vale para o **sync**. Conectar, listar contas e sincronizar categorias são leituras no CA disparadas por clique e funcionam com DRY_RUN ativo.
- Todos os eventos SSE levam `dry_run: true`; o Dashboard mostra o badge "🧪 DRY_RUN".

## Variáveis de ambiente (`backend/.env`)
```env
# Conta Azul
CONTA_AZUL_CLIENT_ID=seu_client_id_aqui
CONTA_AZUL_CLIENT_SECRET=seu_client_secret_aqui
CONTA_AZUL_REDIRECT_URI=http://localhost:8000/api/v1/conta-azul/callback
CONTA_AZUL_ENV=development    # production | development (default no código: production)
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
├── settings.py      # ContaAzulSettings (pydantic-settings, env_prefix="CONTA_AZUL_") + tabela()
├── auth.py          # OAuth, criptografia, _get_valid_access_token
├── receitas.py      # HTTP do CA + contato, categoria, receita, baixa
├── categorias.py    # mapa produto Eskolare → categoria (cache)
├── configuracoes.py # conta/categoria padrão, lista e sync de categorias
├── sync.py          # orquestrador 2 passes + SSE
├── test_auth.py
├── test_conta_azul_api.py
├── test_receitas.py
├── contatos.py      # contato no CA a partir da identidade (+ test_contatos.py)
├── test_configuracoes.py
└── test_conta_azul_sync.py
backend/app/api/v1/conta_azul.py
backend/app/integrations/eskolare/products.py   # sync, listagem e mapeamento de produtos (+ test_products.py)
```
HTTP: **`httpx`** (já é dependência; `requests` não está no requirements). Timeout 30 s em toda chamada.

### `settings.py`
`ContaAzulSettings(BaseSettings)`: `client_id`, `client_secret: SecretStr`, `redirect_uri`, `dry_run: bool = True`,
`data_corte: date`, `auth_url`, `token_url`, `api_base_url`, `frontend_url` (defaults acima),
`encryption_key: SecretStr | None` (alias `ENCRYPTION_KEY`, sem prefixo). Mesmo padrão de `EskolareSettings`.

### `auth.py` — copiar de `conta_azul_v1.py`
| Função legada | Ação |
|---|---|
| `ContaAzulAuthError` | copiar |
| `_encrypt_token`, `_decrypt_token` | copiar (pgcrypto via `engine`) |
| `gerar_e_salvar_state`, `validar_e_consumir_state_no_banco` | copiar; **remover** `CREATE TABLE IF NOT EXISTS` (tabela já existe) |
| `_to_utc`, `_invalidar_cache_token` | copiar (`_to_utc` → `como_utc` de `eskolare/utils.py`) |
| `_get_credentials`, `_save_credentials` | copiar; filtrar por `environment` e gravar com `ON CONFLICT (environment)` |
| `_get_valid_access_token` | copiar; trocar a **recursão** sem limite por loop com até 10 esperas de 2 s → `ContaAzulAuthError` |
| `_refresh_token` | copiar para httpx; **corrigir**: `raise_for_status()` vinha antes do `if not resp.ok` (código morto); 400/401 → `ContaAzulAuthError` |
| `get_authorization_url`, `exchange_code` | copiar; `exchange_code` com timeout e erros tratados |
| `get_credentials` (público) | **não** copiar — substituído por `status_conexao()` (`{conectado, expira_em, ambiente, atualizado_em}`, nunca tokens) |
| `atualizar_parcela` | **não** copiar (fora de escopo) |
Config por `ContaAzulSettings` (sem `load_dotenv`/`os.getenv` soltos). Logs sem tokens nem `state` completo.

### `receitas.py` — copiar de `conta_azul_receitas_v1.py`
| Função | Ação |
|---|---|
| `_request(method, path, **kw)` | **novo**: Bearer, base_url, timeout, retry 401 (1×) e 429/5xx/timeout (3×), `_log_erro_ca` em não-2xx |
| `obter_configuracao` | virou `obter_configuracao_atual` em `configuracoes.py` |
| `_log_erro_ca`, `registrar_log_erro` | fundir em um só `_log_erro_ca` (sessão própria, nunca levanta) |
| `_normalizar_chave`, `_extrair_item_base`, `obter_categoria_mapeada` | **não** usar (lógica do Sophia) → `obter_uuid_produto_eskolare(titulo, uid, padrao)` em `categorias.py`, retorna `(uuid, mapeado)` |
| `escolher_categoria(groups, padrao, mapear)` | **novo**: item de maior `line_total` → `mapear(titulo, uid, padrao)` |
| `montar_descricao(customer_name, order_number, groups)` | **novo**: regra dos 200 chars / `(+X itens)` |
| `montar_parcelas(valor, installments, installment_amount, data_base)` | **novo**: N parcelas com ajuste de centavos e vencimentos (`_somar_meses`) |
| `metodo_pagamento_ca(payment_method)` | **novo** (mapa acima) |
| `obter_ou_criar_contato` | **não** usar (match por nome) → `contatos.resolver` |
| `criar_evento_financeiro(..., parcelas)` | copiar; N parcelas num único POST; retorna `(evento_id, [parcela_ids])`; DRY_RUN |
| `listar_parcelas_evento(evento_id)` | copiar (fallback quando a resposta não traz todos os ids) |
| `buscar_baixa(id_parcela)` | **novo**: `GET .../parcelas/{id}/baixa` → id ou `None`; DRY_RUN → `None` |
| `realizar_baixa(...)` | `POST .../parcelas/{id}/baixa`; retorna `baixa_id`; DRY_RUN |
| `traduzir_erro_para_usuario` | copiar (mensagem amigável no SSE; `mensagem_erro` guarda o texto técnico) |
| `definir_configuracao`, `listar_contas_financeiras`, `sincronizar_mapeamento_categorias` | reescritas em `configuracoes.py`: `salvar_configuracao`, `listar_contas_financeiras_ca`, `sincronizar_categorias_ca` |
| `listar_categorias_receita`, `obter_nome_categoria_por_descricao`, `criar_evento_e_baixar`, `obter_parcela_conta_azul`, `atualizar_parcela_conta_azul`, `obter_uuid_categoria_padrao`, `buscar_parcela_por_referencia` | **não** copiar |
| `processar_baixa_payment_match`, `_processar_baixa_payment_match_interno`, `_limpar_referencia_ca`, `_erro_parcela_inexistente` | **não** copiar (acoplados a `payment_match`/`sophia_lancamento`) |

### `sync.py` — orquestrador
- `_recuperar_enviando()` — regra de `ENVIANDO` preso (acima). Pulado em DRY_RUN.
- `_orders_elegiveis()` — `status IN ('invoiced','delivered') AND date_created >= :data_corte AND (status_envio = 'PENDENTE_ENVIO' OR (status_envio = 'ERRO' AND tentativas_envio < :max))`, `ORDER BY date_created`.
- `_payments_autorizados(order_uids)` — 1 query com `order_uid = ANY(:uids) AND status = 'authorized'`.
- `_enviar_order(order, payments)` — para cada payment sem entradas no JSONB: monta parcelas → `criar_evento_financeiro` → append no JSONB (commit).
- `_payments_elegiveis()` — JOIN com `eskolare_orders`: `p.status = 'authorized'`, mesma regra de status/tentativas, e entrada do JSONB com `payment_uid = p.eskolare_uid` e `baixa_id` nulo.
- `_baixar_payment(payment, entradas)` — loop pelas entradas do payment: `buscar_baixa` → `realizar_baixa` → grava `baixa_id` (commit).
- `_sync_eventos()` — `starting` → `started{total_estimado, dry_run}` → `progress{fase, page, total_so_far, total_estimado, inseridos, erros, dry_run}` (a cada 10 itens e no fim de cada fase) → `done{total, inseridos, erros, receitas, baixas, aguardando, sem_mapeamento, dry_run, duracao_s}`.
  Mesmas chaves do Eskolare → `useSyncStreamMutation`/`Progresso` funcionam sem mudança.
- Lock de execução: `pg_try_advisory_lock(hashtext('ca_sync'))`; ocupado → SSE `error: "Sincronização já em andamento"`.
- `sync_conta_azul()` (bloqueante, cron) e `sync_conta_azul_stream()` (SSE, trata `GeneratorExit` como em `payment_sync.py`). Reutiliza `_sse` de `eskolare/customer_sync.py`.
- Logger `conta_azul.sync`; linha de log por item com `order_number`/`code`, sem CPF/token.

### `api/v1/conta_azul.py` — prefixo `/api/v1/conta-azul`
| Método | Rota | Auth | Descrição |
|---|---|---|---|
| GET | `/status` | JWT | `{conectado, expira_em, ambiente, atualizado_em, dry_run, data_corte, config_ok, pendentes:{receitas, baixas}, erros:{receitas, baixas}, verificar_manual}` — não chama o CA |
| GET | `/connect-url` | JWT | `{url}` (gera e salva `state`) |
| GET | `/callback?code&state` | **sem JWT** (redirect do navegador vindo do CA) — protegido pelo `state` de uso único (10 min) | `exchange_code` → **302** para `{FRONTEND_URL}/dashboard?conta_azul=sucesso` (ou `=erro`) |
| POST | `/disconnect` | JWT | apaga a credencial do ambiente atual → `{conectado: false}`; **403 em produção** (credencial compartilhada com o Streamlit) |
| POST | `/sync/stream` | JWT | SSE (UI) |
| POST | `/sync` | JWT | bloqueante (cron/CLI) |
| GET | `/categorias` | JWT | `[{id, nome}]` da tabela local — não chama o CA |
| GET | `/configuracoes` | JWT | `{config, contas, categorias, aviso}`; CA desconectado → `contas: []` + `aviso` |
| POST | `/configuracoes` | JWT | `{conta_financeira_id, categoria_id}`; categoria desconhecida → 422 |
| POST | `/sync-categorias` | JWT | `{atualizadas}`; desconectado → 409, erro do CA → 502 |
| POST | `/sync/bulk` | JWT | `{payment_uids: [1..500]}` → SSE (também no envio individual) |
| GET | `/contatos?search=` | JWT | mín. 3 letras → `[{id, nome, cpf, emails, ativo}]`; 409/502 |
| GET | `/empresa` | JWT | empresa dona da conexão, mostrada antes de enviar |
| POST | `/payments/{uid}/ignorar`, `/payments/{uid}/restaurar` | JWT | 404 inexistente, 409 já enviado ou sync em andamento |

Em `/api/v1/identidades` (todas com JWT): `GET ""` (lista), `GET /{customers\|orders\|payments}/{uid}`, `POST ""` (`{itens}`: todas ou nenhuma),
`POST /contatos-ca` (parecidos no CA, ao vivo), `PUT /nome-padrao`, `DELETE /{id}`.

Em `/api/v1/eskolare` (todas com JWT):
| Método | Rota | Descrição |
|---|---|---|
| POST | `/sync/products` | catálogo da API + produtos vistos em pedidos não cancelados → `{total, catalogo, pedidos, erros, duracao_s}`. Nunca altera o mapeamento |
| GET | `/products?limit&offset&search&status=mapeado\|pendente` | `{total, items, resumo}` |
| PATCH | `/products/{uid}` | `{conta_azul_uuid, categoria_conta_azul}`; `null` desfaz; 404 produto, 422 categoria |

`Depends(require_auth)` por rota (não no router, por causa do callback). Registrar o router em `main.py`.

## Frontend (Dashboard)
- `src/types/index.ts`: `ContaAzulStatus`.
- `src/hooks/useContaAzulStatus.ts`: `useQuery(['conta-azul-status'])` → `GET /status`.
- `Dashboard.tsx`:
  - Card "Conta Azul": no topo. 🟢 Conectado ao Conta Azul + **Desconectar** (em produção, **Reconectar**) / 🔴 Desconectado + **Conectar Conta Azul** (`GET /connect-url` → `window.location.href = url`); badge **🧪 DRY_RUN** quando ativo; pendentes/erros/verificar manual.
  - `BotaoEnviar` "Enviar para Conta Azul" via `useSyncStreamMutation('/api/v1/conta-azul/sync/stream', ['conta-azul-status','orders','payments'])`; desabilitado se desconectado **e** não DRY_RUN.
  - Ao voltar com `?conta_azul=sucesso|erro`: mensagem + `invalidateQueries(['conta-azul-status'])` + limpar o query param.
- Frontend nunca chama `api-v2.contaazul.com` (só o redirect de login do OAuth, que é navegação).

### Telas
- `pages/Dashboard.tsx`: `FluxoCard` em 3 passos: baixar tudo (clientes → pedidos → pagamentos → produtos, para na 1ª falha), revisar, enviar todos os pendentes (com confirmação).
- `pages/Payments.tsx` e `pages/Orders.tsx`: seleção + barra de envio (`BulkActionBar`), ações por linha (`AcoesLinha`) e `IdentidadeModal`, via `useEnvioContaAzul`.
  Um pedido age sobre todos os seus pagamentos autorizados (`pagamentos_envio`); pedido sem pagamento autorizado só vai no envio geral.
- `pages/Customers.tsx`: ✓/✗ no Sophia e no Conta Azul, origem, vínculo no CA e edição do contato.
  - `GET /eskolare/customers?search&origem` → cada item com `nome_pedido, sophia, conta_azul, origem, contato_ca`; `resumo` com `por_origem` e `confirmados`.
  - Presença: nome normalizado (cadastro ou pedido); no Sophia (`student_responsible`), também e-mail. `conta_azul` lê sempre `conta_azul_contato` (produção).
  - `contato_ca`: `null` = identidade não confirmada; `vinculado` = contato já definido no ambiente atual.
- `pages/Identities.tsx` (`/identities`): revisão e confirmação em lote das pessoas.
- `pages/Products.tsx` (`/products`): sincronizar, buscar, filtrar Todos/Pendentes/Mapeados; o select de categoria salva na hora.
- `pages/Settings.tsx` (`/settings`): conta financeira e categoria padrão; "Sincronizar Categorias do CA".
- Conexão OAuth: `ConexaoContaAzul`, em Configurações. O callback volta para o Dashboard, que mostra o toast.

## Testes
- `test_receitas.py`: `escolher_categoria` (maior linha; sem linhas → padrão; sem mapeamento → `mapeado=False`); `montar_descricao` (≤ 200, corta título inteiro, `(+X itens)`); `montar_parcelas` (N=1; N=3 com resíduo na última; soma = valor; 31/01 → 28/02); `metodo_pagamento_ca`; payload de receita com N parcelas e baixa (`httpx.MockTransport`); 401 → refresh + retry; 400 no doc → recria sem doc; DRY_RUN sem HTTP.
- `test_auth.py`: cache válido não toca o banco; lock ocupado → espera limitada → `ContaAzulAuthError`; `_refresh_token` 400 → `ContaAzulAuthError`.
- `test_conta_azul_sync.py`: sequência SSE; order com 2 payments → 2 receitas e JSONB com N₁+N₂ entradas; falha no 2º payment → `ERRO` com o 1º preservado; baixa pula parcela já baixada (`buscar_baixa`); `ContaAzulAuthError` aborta sem marcar `ERRO`; **DRY_RUN: 0 chamadas HTTP e 0 UPDATE em `eskolare_*`**; nenhuma query cita `payment_match`/`sophia_lancamento`.

## Tarefas
- [x] Criar `SPEC_CONTA_AZUL.md`
- [x] `settings.py` + `auth.py` (+ `test_auth.py`)
- [x] `receitas.py` (+ `test_receitas.py`)
- [x] `sync.py` (+ `test_conta_azul_sync.py`)
- [x] `api/v1/conta_azul.py` + `main.py`
- [x] Frontend: card de status + botão no Dashboard (hoje `FluxoCard` + `ConexaoContaAzul`)
- [x] Ambientes (`CONTA_AZUL_ENV`), produtos e configurações (backend + telas + SQL)
- [ ] Cadastrar `redirect_uri` no painel do CA
- [ ] Conectar a conta de teste → sincronizar categorias → salvar configuração → sincronizar e mapear produtos
- [ ] Rodar em DRY_RUN; revisar payloads no log e `sem_mapeamento`
- [ ] Envio real com `DATA_CORTE` restrito a poucos pedidos; conferir no CA; rodar 2× → 0 duplicatas

## Verificação manual
1. `curl -N -X POST -H "Authorization: Bearer $JWT" localhost:8000/api/v1/conta-azul/sync/stream` com DRY_RUN → eventos SSE, `[DRY_RUN]` nos logs, `SELECT COUNT(*) FROM eskolare_orders WHERE status_envio <> 'PENDENTE_ENVIO' OR conta_azul_parcelas <> '[]'` = 0.
2. Conectar pelo Dashboard → `/status.conectado = true`.
3. Real (DRY_RUN=false, corte restrito): receitas com N parcelas e baixas no CA; `conta_azul_parcelas`/`conta_azul_baixa_id` preenchidos.
4. Rodar de novo → 0 novos envios (idempotência).

## Fora de escopo (fase 2)
- Order cancelada/estornada depois de enviada; payment `refunded` após baixa (estorno no CA).
- Baixa das parcelas de cartão nas datas reais de repasse da operadora (MVP: todas na `date_paid`); taxas do gateway (`taxa`).
- Conciliação Sophia (`payment_match`).
