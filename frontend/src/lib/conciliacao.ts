import type { AcaoCa, CaStatus, ReconStatus } from '../types';
import type { Tom } from './tons';

/**
 * Status de conciliação → rótulo, cor e explicação. Regras no backend (services/conciliacao_eskolare.py).
 * Verde = bate · âmbar = estorno legítimo (não é erro) · cinza = ainda sem dados · vermelho = conferir.
 */
export const RECON: Record<ReconStatus, { label: string; tom: Tom; dica: string }> = {
  OK:                      { label: 'Conciliado',          tom: 'verde',    dica: 'Valores da Eskolare batem com a parcela' },
  REVERTIDO:               { label: 'Estornado',           tom: 'ambar',    dica: 'Estorno legítimo: não é erro' },
  COM_PENDENCIA:           { label: 'Parcela a conferir',  tom: 'vermelho', dica: 'Alguma parcela deste pagamento não bate' },
  CHARGEBACK:              { label: 'Chargeback',          tom: 'vermelho', dica: 'O cliente contestou: conferir no Conta Azul' },
  DIVERGENTE_VALOR:        { label: 'Valor divergente',    tom: 'vermelho', dica: 'Bruto diferente da venda (ou soma das parcelas diferente do total)' },
  DIVERGENTE_TAXA:         { label: 'Taxa divergente',     tom: 'vermelho', dica: 'Comissão ou antecipação diferente das transações' },
  NET_INCONSISTENTE:       { label: 'Líquido incoerente',  tom: 'vermelho', dica: 'Líquido ≠ bruto − comissão − antecipação' },
  TX_INCOMPLETAS:          { label: 'Transações faltando', tom: 'vermelho', dica: 'Falta a venda ou a comissão' },
  DIVERGENTE_INSTALLMENTS: { label: 'Parcelas divergentes', tom: 'vermelho', dica: 'Número de parcelas diferente do pagamento' },
  SEM_TX:                  { label: 'Sem transações',      tom: 'cinza',    dica: 'Sincronize as transações da Eskolare' },
  SEM_BATCHES:             { label: 'Sem parcelas',        tom: 'cinza',    dica: 'A Eskolare ainda não gerou as parcelas' },
};

/** Situação da parcela no Conta Azul. Regras no backend (ca_status_parcela). */
export const CA: Record<CaStatus, { label: string; tom: Tom; dica: string }> = {
  NAO_ENVIADO: { label: 'Não enviado', tom: 'cinza',    dica: 'A entrada ainda não foi criada no Conta Azul' },
  ENVIANDO:    { label: 'Enviando',    tom: 'azul',     dica: 'Envio ou baixa em andamento' },
  EM_ABERTO:   { label: 'Em aberto',   tom: 'azul',     dica: 'Entrada criada; a baixa entra quando a Eskolare sacar' },
  BAIXADO:     { label: 'Baixado',     tom: 'verde',    dica: 'Recebimento registrado no Conta Azul' },
  ERRO:        { label: 'Erro',        tom: 'vermelho', dica: 'O envio ou a baixa falhou: veja o motivo e reenvie' },
  VERIFICAR:   { label: 'Verificar',   tom: 'ambar',    dica: 'Chargeback ou inconsistência: conferir no Conta Azul' },
  IGNORADO:    { label: 'Ignorado',    tom: 'cinza',    dica: 'Não vai para o Conta Azul' },
};

/** Motivo do envio recusado (backend: sync._motivo_pulado) → o que fazer. */
export const DICA_BLOQUEIO: Record<string, { curto: string; fazer: string }> = {
  'pedido ainda não sincronizado':       { curto: 'pedido não sincronizado', fazer: 'Sincronize a Eskolare em Pedidos e depois em Pagamentos.' },
  'pedido não faturado nem entregue':    { curto: 'pedido não faturado',     fazer: 'Só vão ao Conta Azul pedidos faturados ou entregues. Aguarde a Eskolare faturar.' },
  'pedido anterior à data de corte':     { curto: 'antes do corte',          fazer: 'Pedidos anteriores à data de corte não são enviados.' },
  'pagamento não autorizado':            { curto: 'não autorizado',          fazer: 'Só pagamentos autorizados viram entrada no Conta Azul.' },
  'precisa de verificação manual no Conta Azul': { curto: 'verificar no CA', fazer: 'Confira este pedido no Conta Azul antes de enviar.' },
};
export const dicaBloqueio = (motivo: string) => DICA_BLOQUEIO[motivo] ?? { curto: motivo, fazer: motivo };

export const ACAO_CA: Record<AcaoCa, string> = { enviar: 'Enviar', baixar: 'Dar baixa', reenviar: 'Reenviar' };

/** Colunas da tabela (cabeçalho do pagamento e expansão ocupam todas). */
export const COLUNAS = 9;

/** Expansão aberta por padrão: só o que precisa de atenção (verde fica fechado). */
export const precisaAtencao = (s: ReconStatus) => s !== 'OK';

/** Situação do dinheiro da parcela na Eskolare. */
export const BATCH_STATUS: Record<string, { label: string; tom: Tom }> = {
  PENDING:   { label: 'Pendente',   tom: 'cinza' },
  AVAILABLE: { label: 'Disponível', tom: 'azul' },
  WITHDRAWN: { label: 'Sacada',     tom: 'verde' },
  COMPLETED: { label: 'Concluída',  tom: 'verde' },
  REVERTED:  { label: 'Estornada',  tom: 'ambar' },
};

export const EVENTOS: Record<string, string> = {
  sale: 'Venda', 'commission-payable': 'Comissão Eskolare', 'anticipation-cost': 'Custo de antecipação',
  chargeback: 'Chargeback', withdrawal: 'Saque',
};

export const TX_STATUS: Record<string, string> = {
  pending: 'pendente', available: 'disponível', withdrawn: 'sacada', completed: 'concluída', reverted: 'estornada',
};
