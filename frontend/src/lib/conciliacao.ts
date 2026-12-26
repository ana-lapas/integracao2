import type { CaStatus, EstadoConciliacao, Money, ParcelaConciliacao, ReconStatus } from '../types';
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

/** Ação de uma linha de grupo (no máximo uma). `enviar` e `recriar` valem para o pagamento inteiro. */
export type AcaoGrupo = 'enviar' | 'baixar' | 'reenviar' | 'recriar';

interface InfoEstado {
  label: string; tom: Tom; dica: string;
  contagem: [string, string];           // singular, plural: "1 concluída", "9 concluídas"
  acao?: AcaoGrupo; botao?: string;
}

/**
 * Estado consolidado → rótulo, cor, explicação e o próximo passo. A regra é do backend
 * (conciliacao_eskolare.estado_parcela); aqui só a apresentação. Ordem = prioridade da tela.
 */
export const ESTADO: Record<EstadoConciliacao, InfoEstado> = {
  VERIFICAR:            { label: 'Verificar no CA', tom: 'ambar', contagem: ['para verificar', 'para verificar'],
                          dica: 'Chargeback ou estorno depois da baixa: conferir no Conta Azul (o sistema não ajusta sozinho).' },
  APAGADA:              { label: 'Apagada no CA', tom: 'vermelho', contagem: ['apagada no CA', 'apagadas no CA'], acao: 'recriar', botao: 'Recriar entrada',
                          dica: 'A parcela sumiu do Conta Azul. Recriar confere no CA antes e cria uma entrada nova.' },
  ERRO_CA:              { label: 'Erro no CA', tom: 'vermelho', contagem: ['com erro', 'com erro'], acao: 'reenviar', botao: 'Reenviar',
                          dica: 'O envio ou a baixa falhou. Reenviar consulta o Conta Azul antes de tentar de novo.' },
  DIVERGENTE:           { label: 'Valores divergentes', tom: 'vermelho', contagem: ['divergente', 'divergentes'],
                          dica: 'Os valores da Eskolare não batem com a parcela: veja as transações.' },
  PRONTO_BAIXA:         { label: 'Sacada, falta a baixa', tom: 'azul', contagem: ['pronta para baixa', 'prontas para baixa'], acao: 'baixar', botao: 'Dar baixa',
                          dica: 'A Eskolare já sacou e a entrada existe no CA. O cron dá a baixa às 06h/18h; o botão antecipa.' },
  PRONTO_ENVIO:         { label: 'Sem entrada no CA', tom: 'azul', contagem: ['sem entrada no CA', 'sem entrada no CA'], acao: 'enviar', botao: 'Criar entrada no CA',
                          dica: 'O pagamento ainda não foi enviado. Cria 1 entrada em aberto com todas as parcelas.' },
  PROCESSANDO:          { label: 'Processando', tom: 'azul', contagem: ['processando', 'processando'],
                          dica: 'Envio ou baixa em andamento.' },
  BLOQUEADO:            { label: 'Envio bloqueado', tom: 'cinza', contagem: ['bloqueada', 'bloqueadas'],
                          dica: 'O envio recusaria este pagamento: veja o motivo.' },
  AGUARDANDO_SAQUE:     { label: 'Aguardando saque', tom: 'azul', contagem: ['aguardando saque', 'aguardando saque'],
                          dica: 'Disponível na Eskolare, ainda não caiu na conta da escola. A baixa vem depois do saque.' },
  AGUARDANDO_LIBERACAO: { label: 'Aguardando liberação', tom: 'cinza', contagem: ['aguardando liberação', 'aguardando liberação'],
                          dica: 'A Eskolare ainda não liberou esta parcela.' },
  ESTORNADO:            { label: 'Estornado', tom: 'ambar', contagem: ['estornada', 'estornadas'],
                          dica: 'Estornada ou ignorada: não vai para o Conta Azul (não é erro).' },
  CONCLUIDO:            { label: 'Concluído', tom: 'verde', contagem: ['concluída', 'concluídas'],
                          dica: 'Sacada pela Eskolare e baixada no Conta Azul, com os valores batendo.' },
};
export const ORDEM_ESTADOS = Object.keys(ESTADO) as EstadoConciliacao[];

/** Colunas da tabela (expandir + 8). O cabeçalho do pagamento e a expansão ocupam todas. */
export const COLUNAS = 9;

// --- agrupamento das parcelas (SPEC_UI_CONCILIACAO §2.2) -------------------------------------
const CENTAVO = 0.011;   // parcelas diferem em 1 centavo por arredondamento: isso não separa grupos
const num = (v: Money) => Number(v) || 0;
const taxa = (p: ParcelaConciliacao) => num(p.commission_amount) + num(p.anticipation_amount);
const perto = (a: number, b: number) => Math.abs(a - b) <= CENTAVO;

export interface Intervalo { de: string | null; ate: string | null; }
export interface GrupoParcelas {
  chave: string;                        // batch + 1ª parcela (estável entre recargas)
  parcelas: ParcelaConciliacao[];
  rotulo: string;                       // "1/12–9/12" ou "10/12"
  estado: EstadoConciliacao;
  batch_uid: string; batch_number: string | null;
  bruto: number; taxa: number; liquido: number;   // os da maioria das parcelas
  diferencas: string[];                 // "Parcelas 7/12–9/12: bruto R$ 527,97" (arredondamento)
  saques: string[];                     // códigos distintos, na ordem
  dataSaque: Intervalo; liquidacao: Intervalo;
}

/** `p` entra no bloco? Vem logo depois da última, mesma situação, e valores a ±1 centavo da 1ª
 *  (comparar com a 1ª impede que diferenças pequenas se acumulem parcela a parcela). */
function cabe(bloco: ParcelaConciliacao[], p: ParcelaConciliacao): boolean {
  const primeira = bloco[0], ultima = bloco[bloco.length - 1];
  return p.installment === ultima.installment + 1
    && p.batch_number === primeira.batch_number && p.batch_status === primeira.batch_status
    && p.estado === primeira.estado && p.ca_status === primeira.ca_status
    && perto(num(p.gross_amount), num(primeira.gross_amount)) && perto(taxa(p), taxa(primeira))
    && perto(num(p.net_amount), num(primeira.net_amount));
}

const faixa = (ps: ParcelaConciliacao[], total: number) => {
  const de = ps[0].installment, ate = ps[ps.length - 1].installment;
  return de === ate ? `${de}/${total}` : `${de}/${total}–${ate}/${total}`;
};

/** O valor mais comum (empate: o da 1ª parcela). */
function maioria(valores: number[]): number {
  const contagem = new Map<string, number>();
  valores.forEach(v => contagem.set(v.toFixed(2), (contagem.get(v.toFixed(2)) ?? 0) + 1));
  let melhor = valores[0].toFixed(2);
  contagem.forEach((n, v) => { if (n > (contagem.get(melhor) ?? 0)) melhor = v; });
  return Number(melhor);
}

function intervalo(datas: (string | null)[]): Intervalo {
  const ok = datas.filter((d): d is string => !!d).sort();
  return { de: ok[0] ?? null, ate: ok[ok.length - 1] ?? null };
}

const brl = (v: number) => v.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });

/** Parcelas → grupos de parcelas CONSECUTIVAS iguais (mesmo batch, situação e valores, ±1 centavo). */
export function agruparParcelas(parcelas: ParcelaConciliacao[], total: number): GrupoParcelas[] {
  const ordenadas = [...parcelas].sort((a, b) => a.installment - b.installment);
  const blocos: ParcelaConciliacao[][] = [];
  for (const p of ordenadas) {
    const atual = blocos[blocos.length - 1];
    if (atual && cabe(atual, p)) atual.push(p);
    else blocos.push([p]);
  }
  return blocos.map(ps => {
    const bruto = maioria(ps.map(p => num(p.gross_amount)));
    const tx = maioria(ps.map(taxa));
    const liquido = maioria(ps.map(p => num(p.net_amount)));
    const diferentes = ps.filter(p => num(p.gross_amount).toFixed(2) !== bruto.toFixed(2)
      || taxa(p).toFixed(2) !== tx.toFixed(2) || num(p.net_amount).toFixed(2) !== liquido.toFixed(2));
    const diferencas = diferentes.length
      ? [`${diferentes.length === 1 ? 'Parcela' : 'Parcelas'} ${faixa(diferentes, total)}: bruto ${brl(num(diferentes[0].gross_amount))}, `
        + `líquido ${brl(num(diferentes[0].net_amount))} (arredondamento de centavos)`]
      : [];
    return {
      chave: `${ps[0].batch_uid}:${ps[0].installment}`, parcelas: ps, rotulo: faixa(ps, total), estado: ps[0].estado,
      batch_uid: ps[0].batch_uid, batch_number: ps[0].batch_number, bruto, taxa: tx, liquido, diferencas,
      saques: [...new Set(ps.map(p => p.withdrawal_code).filter((c): c is string => !!c))],
      dataSaque: intervalo(ps.map(p => p.data_saque)), liquidacao: intervalo(ps.map(p => p.data_liquidacao)),
    };
  });
}

/** Linha de progresso do cabeçalho: "9 concluídas · 1 aguardando saque", na ordem de prioridade. */
export function resumoProgresso(progresso: Partial<Record<EstadoConciliacao, number>>) {
  return ORDEM_ESTADOS.filter(e => (progresso[e] ?? 0) > 0).map(e => {
    const n = progresso[e]!, info = ESTADO[e];
    return { estado: e, n, tom: info.tom, texto: `${n} ${info.contagem[n === 1 ? 0 : 1]}` };
  });
}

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
