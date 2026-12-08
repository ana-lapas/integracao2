import type { Money } from '../types';
import { fmtBRL, toNumber } from './orderStatus';

/** Status de payment da Eskolare → rótulo pt-BR + cor do badge. Fonte única (filtros, cards, tabela, drawer). */
export const PAYMENT_STATUS: Record<string, { label: string; cor: string }> = {
  'authorized':         { label: 'Autorizado',           cor: '#28a745' },
  'waiting':            { label: 'Aguardando',           cor: '#b8860b' },
  'refunded':           { label: 'Reembolsado',          cor: '#6f42c1' },
  'partially-refunded': { label: 'Parcial. reembolsado', cor: '#9775fa' },
  'reversed':           { label: 'Estornado',            cor: '#dc3545' },
  'cancelled':          { label: 'Cancelado',            cor: '#868e96' },
  'not-authorized':     { label: 'Negado',               cor: '#e8590c' },
  'error':              { label: 'Erro',                 cor: '#c92a2a' },
};

/** Cards do topo (SPEC_PAYMENTS.md): além do Total. */
export const PAYMENT_STATUS_CARDS = [
  { status: 'authorized', titulo: 'Autorizados' },
  { status: 'refunded', titulo: 'Reembolsados' },
  { status: 'reversed', titulo: 'Estornados' },
];

export const paymentStatusLabel = (s: string) => PAYMENT_STATUS[s]?.label ?? s;
export const paymentStatusCor = (s: string) => PAYMENT_STATUS[s]?.cor ?? '#495057';

/** "3x R$ 31,60" quando parcelado; "À vista" caso contrário. */
export const fmtParcelas = (n: number | null, valor: Money) =>
  n && n > 1 ? `${n}x ${fmtBRL(valor)}` : 'À vista';

/** Taxas (interest_rate, monthly_interest_rate) exibidas como a API manda, sem zeros à direita.
 *  A unidade (fração ou %) não está documentada — não assumimos "%". */
export const fmtTaxa = (v: Money) => { const n = toNumber(v); return n == null || Number.isNaN(n) ? '—' : String(n); };
