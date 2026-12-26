# SPEC — Conciliação Eskolare: agrupar parcelas e eliminar repetição

## 1. Objetivo
Eliminar repetição visual (batch/valores/status por parcela), trazer para o
nível visível informações hoje escondidas no expand (saque e liquidação) e
substituir as 3 colunas de status por 1 coluna consolidada + progresso.

## 2. Regras de exibição

### 2.1. Cabeçalho do pagamento (2-3 linhas fixas)
- Linha 1: `code` · `customer_name`
- Linha 2: `total` (`installments` × `installment_amount`) · data de pagamento
  (`auth_date`/`date_paid`) · `order_number`
- Linha 3 (progresso): contagem de parcelas por estado consolidado
  (ex.: `🟢 9 concluídas · 🔵 1 aguardando saque · ⚪ 2 aguardando liberação`).
  Só exibir badge de divergência se `recon != OK`. Remover o selo "Conciliado"
  do caminho feliz.
- Título do produto (`lines`/`groups`): mover para tooltip/"Detalhes" ou texto
  secundário truncado — não competir com código/cliente/valor.

### 2.2. Agrupar parcelas iguais (nível batch/estado)
Agrupar parcelas consecutivas com mesmo `(batch_number, batch_status,
ca_status, gross_amount, commission_amount, net_amount)` em **1 linha de grupo**:
- Rótulo: `1/12–9/12` (ou `10/12` se isolada).
- Mostrar 1×: `batch_number`, `bruto`, `taxa`, `líquido`.
- Trazer para o grupo o que hoje está só no expand:
  - **Saque**: `withdrawal_id` + `withdrawal.date` (se houver);
  - **Liquidação**: `sale_tx.date`.
- Expandir o grupo → lista as parcelas individuais + transações (`sale`,
  `commission-payable`, `commission-receivable`), lazy.
- Parcelas com valores/estados diferentes quebram em subgrupos (ex.: `1/12–9/12`
  Sacada/Baixado, `10/12` Disponível, `11/12–12/12` Pendente).

### 2.3. Coluna única "Situação / Próximo passo"
Substituir na linha principal as 3 colunas (`Na Eskolare`, `Conta Azul`,
`Conciliação`) por 1 coluna consolidada. Detalhes ficam em tooltip/expand.

| Estado consolidado | Condição | Badge / Ação |
|---|---|---|
| `CONCLUIDO` | Eskolare Sacada + CA Baixado + valores OK | 🟢 Concluído (sem botão) |
| `PRONTO_BAIXA` | Eskolare Sacada + CA Em aberto + valores OK | 🔵 [Dar baixa] |
| `PRONTO_ENVIO` | não enviado + pedido sincronizado + disponível/sacado | 🔵 [Enviar] |
| `AGUARDANDO_SAQUE` | Eskolare Disponível | 🔵 Aguardando saque |
| `AGUARDANDO_LIBERACAO` | Eskolare Pendente | ⚪ Aguardando liberação |
| `ERRO_CA` | `status_envio='ERRO'` técnico | 🔴 Erro [Reenviar] |
| `APAGADA` | entrada/parcela sumiu no CA | 🔴 [Recriar entrada] |
| `VERIFICAR` | chargeback/disputa (RN-15) | 🟡 Verificar no CA |
| `ESTORNADO` | batch REVERTED | ⚠️ Estornado/Ignorado |
| `DIVERGENTE` | `recon != OK` | 🔴 Divergente (valores) |

- Nome "Conciliado" sai do caminho feliz (era confundido com "tudo pago").
- Máximo 1 botão por linha de grupo.
- Em `CONCLUIDO`, esconder as 3 colunas antigas; mostrar `Valores OK` só em
  tooltip ou omitir.

### 2.4. Ordenação e atenção
- Ordenação padrão: prioridade (ERRO/APAGADA/DIVERGENTE/VERIFICAR →
  PRONTO_ENVIO/PRONTO_BAIXA → AGUARDANDO_* → CONCLUIDO).
- Barra no topo com contagens clicáveis por estado (filtra a lista).

### 2.5. Investigar `batch_number` repetido
Na captura, 12 parcelas exibem o mesmo `SPL-46FJ8XV`. Verificar:
- Se é o comportamento real (1 batch por pagamento) → agrupar é correto.
- Se deveria ser 1 `batch_number` por parcela e o sync está sobrescrevendo →
  reportar/corrigir no backend (não mascarar só na UI).