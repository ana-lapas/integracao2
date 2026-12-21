# Integração Eskolare → Conta Azul: entradas e baixas

Regras de negócio numeradas (RN-01 a RN-15): `backend/app/services/conta_azul/__init__.py`.
Spec de origem: `SPEC_ESKOLARE_TRANSACTIONS.md` (com as correções abaixo, vindas dos dados reais).

## Fluxo
```
Eskolare ──(pedidos/pagamentos)──▶ banco ──(entradas em aberto)──▶ Conta Azul
Eskolare ──(transações)──────────▶ banco ──(fila de baixas: worker)──▶ Conta Azul (baixa)
```
1. **Sincronizar Eskolare** (Dashboard, passo 1): clientes → pedidos → pagamentos → **transações** → produtos.
2. **Enviar para Conta Azul** (passo 3): cria 1 receita por pagamento, com N parcelas **em aberto** (RN-02/03).
   Vencimento de cada parcela = data de liquidação na Eskolare, quando as transações já existem (RN-05).
3. **Baixa automática**: quando a Eskolare **saca** uma parcela (status `withdrawn`/`completed`), ela entra na
   fila e o worker dá a baixa no CA. Status `available` NÃO baixa: o dinheiro ainda está na conta da Eskolare.

## Transações (o que a API realmente devolve)
- `GET financial/transactions/?date_updated_after=…` — seguir `next` até `null`.
- **1 batch = 1 pagamento** (não 1 parcela): cada transação traz o seu `installment`. Uma compra em 12x é
  1 batch com 24 transações (venda + comissão por parcela), e cada parcela é sacada num mês diferente.
- Eventos vistos: `sale`, `commission-payable`, `anticipation-cost`, `chargeback`, `withdrawal` (sem batch).
  Não há `commission-receivable` nesta escola.
- Status vistos: `pending`, `available`, `withdrawn`. `cleared` é ignorado (vale o `status`).
- Data do saque: `withdrawal.date_completed`.
- **Nunca gravados**: `funding_instrument` (cartão), dados bancários do saque e `deposit_receipt` (link assinado).

## Tabelas (`backend/migrations/2026-12-19_transacoes.sql`)
| Tabela | Linha | Quem escreve |
|---|---|---|
| `eskolare_transactions` | 1 por `transaction.uid` | sync (`integrations/eskolare/transactions.py`) |
| `eskolare_batches` | 1 por **batch + parcela** | sync (valores/status) e worker (`conta_azul_*`, `status_envio`) |
| `outbox_jobs` | 1 por baixa (`dedup_key = baixa:{ambiente}:{batch}:{parcela}`) | `services/baixas/fila.py` e worker |

`eskolare_orders`/`eskolare_payments` não mudam. A parcela do CA vem de `eskolare_orders.conta_azul_parcelas`
(mesmo **pagamento** e `numero == installment`).

O Supabase já teve uma versão antiga destas 3 tabelas (com `raw_payload`, `attempts`, `run_after`). A migração
troca a versão antiga **só se estiver vazia**; com dados, para sem mudar nada. Enquanto a migração não roda,
`fila.schema_pronto()` segura tudo com a mensagem "Banco desatualizado: rode …":
- **`/conta-azul/baixas`** responde 503.
- **O sync de transações** para antes de chamar a Eskolare.
- **O worker** só avisa no log.
- **O envio ao CA** segue, sem enfileirar baixas.

Postmortem 2026-12-20 ("Network Error" no `/baixas` e "Erro interno no sync"): a migração não tinha rodado,
então `UndefinedColumn` virava 500. O 500 saía **sem header CORS**, e o axios via "Network Error". Correções:
- o middleware do `main.py` responde o 500 com `detail` + `rid`, dentro do CORS;
- `mensagem_erro` mostra o tipo do erro e o `rid` (ou "Banco desatualizado") em vez de esconder tudo.

## Decisões
| Ponto | Decisão | Por quê |
|---|---|---|
| Valores da baixa | `valor_bruto` = valor da parcela no CA; `taxa` = comissão + antecipação | Testado na conta de teste: a parcela fica **Quitada** e o CA calcula o líquido. Com "líquido e taxa 0" ficava "Recebido parcial" |
| Data da baixa | `withdrawal.date_completed`; sem ela, data de liquidação | Data de caixa. Nunca `auth_date`/`due_date` |
| Estorno antes da baixa | Ignorado | Nada a fazer no CA |
| Chargeback / estorno depois da baixa | "Verificar no CA" + alerta | Estorno automático no CA não validado (§12.4) |
| Baixa feita à mão no CA | Respeitada: o worker só grava o id | Consulta a parcela antes de todo POST |

## Worker (`services/baixas/worker.py`)
- Roda a cada 60 s dentro do FastAPI (`BAIXAS_WORKER=off` desliga) e pelo botão "Processar agora".
- Claim com `FOR UPDATE SKIP LOCKED`; job preso em RUNNING > 10 min volta à fila.
- Antes do POST: `GET .../parcelas/{id}/baixa`. Se já existe, só grava o id (crash depois do 200, ou baixa manual).
- 4xx → FAILED (sem nova tentativa). 5xx/timeout/rede → 60 s, 5 min, 30 min, 2 h, 6 h…, até 8; depois FAILED.
- Sem conexão com o CA: reagenda sem gastar tentativa. Em `CONTA_AZUL_DRY_RUN=true` não processa.
- Falhas e "verificar" aparecem no Dashboard (painel "Baixas automáticas") e no log CRITICAL.

## Teste × produção
Baixas e jobs guardam o ambiente. `migrations/virada_producao.sql` também limpa as baixas e os jobs da conta de teste.

## Verificação feita (2026-12-19)
- 5.895 transações reais num banco descartável: 2.717 parcelas, 0 dado sensível, 2º sync sem duplicar.
- 219 baixas simuladas (CA falso), 0 com taxa incoerente; 2ª passada do worker sem novas baixas; 12 chargebacks em "verificar".
- Conta de teste do CA: baixa com bruto + taxa → Quitado, líquido correto.

## Tela de conciliação (`/conciliacao`)
Sem tabela nova nem view. Leitura e regras em `backend/app/services/conciliacao_eskolare.py`; ações em `services/conciliacao_acoes.py`.

**Como a tela se organiza:**
- cabeçalho = pagamento;
- linha = parcela (batch + installment);
- expansão = transações, buscadas só quando a linha abre.

**Regras por parcela:**
- precisa ter `sale` e `commission-payable`; `anticipation-cost` é opcional;
- líquido = bruto − comissão − antecipação;
- tolerância de ±0,01;
- chargeback → vermelho; estorno → âmbar.

**Regras por pagamento:**
- número de parcelas igual a `installments` e soma do bruto igual a `amount`;
- se uma parcela está vermelha, o cabeçalho fica "Parcela a conferir", nunca verde.

**Cache em memória, sem Redis:**
- 60 s, com stale-while-revalidate;
- o sync de transações invalida de verdade;
- o worker de baixas invalida de forma suave.

**Desempenho:** a carga sem cache leva segundos fora do Railway. O motivo é a transferência das ~2.700 parcelas desde o Supabase; a query em si leva ~20 ms.

**Coluna Conta Azul** (`ca_status`, derivado, não gravado). Precedência:
IGNORADO > VERIFICAR > ERRO > ENVIANDO > BAIXADO > EM_ABERTO > NAO_ENVIADO.
- ENVIANDO = pagamento `ENVIANDO` ou job de baixa PENDING/RUNNING da parcela no ambiente atual.
- VERIFICAR = chargeback e demais `VERIFICAR_MANUAL` (RN-15): sem botão.
- A faixa "Parcelas no Conta Azul" conta parcelas por estado e filtra (`?ca=`).

**Ações (no máximo um botão por linha):**
- **Enviar** (NÃO ENVIADO, pagamento autorizado, parcela não estornada) e **Enviar pedido** (cabeçalho): o envio normal (`/conta-azul/sync/bulk`), sempre do pagamento inteiro (1 entrada com N parcelas). O modal avisa quantas parcelas vão.
- **Dar baixa** (EM ABERTO + parcela sacada, sem chargeback): RN-16. Mesmo job do outbox, mesma regra e mesmo valor do worker (bruto + taxa); processado na hora numa thread e acompanhado pelo front a cada 1 s (`GET /jobs/{id}`). Clique duplo cai no mesmo job (`dedup_key`).
- **Reenviar** (ERRO): envio que falhou → volta ao Enviar; parcela já baixada no CA → só grava o id; parcela existe sem baixa → fila; parcela **apagada no CA** (GET 404 e fora da lista do evento) → oferece **Recriar entrada**.
- **Recriar entrada** (RN-17): só com todas as parcelas do pagamento ausentes do CA. Esquece a entrada no banco (JSON do pedido, ids das parcelas, jobs) e chama o envio normal; as baixas das parcelas sacadas entram sozinhas depois. Nada é apagado no CA.
- Em `CONTA_AZUL_DRY_RUN`, Dar baixa/Reenviar/Recriar respondem 409.
- Sem link "Ver no CA": não há URL estável e documentada da parcela na interface web do Conta Azul.
- **Envio recusado:** a tela usa a mesma regra do envio (`sync._motivo_pulado`). Quando o envio recusaria (pedido não sincronizado, não faturado, antes do corte…), a linha mostra o motivo no lugar de [Enviar] e o painel diz o que fazer. O toast do envio lista `código (motivo)` de até 3 pulados.

**Cabeçalho e painel:** o cabeçalho mostra responsável, 1º item (+N), pedido e data do pedido (títulos agregados no SQL, sem trazer o `groups` inteiro). A busca acha também por responsável e produto. [Detalhes] abre o painel com cliente, alunos e produtos (`ItensPedido`, o mesmo do detalhe do pedido), pagamento e situação no Conta Azul.

**Pagamento órfão (corrigido em 2026-12-20):** um pagamento sincronizado antes do seu pedido ficava com `order_uid` nulo para sempre (o sync incremental não o buscava de novo) e o envio o recusava por "pedido ainda não sincronizado". Agora `payments.religar_orfaos` liga esses pagamentos a cada página do sync de pedidos e no fim do sync de pagamentos.
