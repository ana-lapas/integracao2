import type { Money } from '../types';
import { fmtBRL, toNumber } from './orderStatus';
import type { Tom } from './tons';

/** Status de payment da Eskolare → rótulo pt-BR + tom do badge. Fonte única (filtros, cards, tabela, drawer). */
export const PAYMENT_STATUS: Record<string, { label: string; tom: Tom }> = {
  'authorized':         { label: 'Autorizado',           tom: 'verde' },
  'waiting':            { label: 'Aguardando',           tom: 'ambar' },
  'refunded':           { label: 'Reembolsado',          tom: 'ciano' },
  'partially-refunded': { label: 'Parcial. reembolsado', tom: 'ciano' },
  'reversed':           { label: 'Estornado',            tom: 'vermelho' },
  'cancelled':          { label: 'Cancelado',            tom: 'cinza' },
  'not-authorized':     { label: 'Negado',               tom: 'laranja' },
  'error':              { label: 'Erro',                 tom: 'vermelho' },
};

export const paymentStatusLabel = (s: string) => PAYMENT_STATUS[s]?.label ?? s;
export const paymentStatusTom = (s: string): Tom => PAYMENT_STATUS[s]?.tom ?? 'cinza';

/** "3x R$ 31,60" quando parcelado; "À vista" caso contrário. */
export const fmtParcelas = (n: number | null, valor: Money) =>
  n && n > 1 ? `${n}x ${fmtBRL(valor)}` : 'À vista';

/** Taxas (interest_rate, monthly_interest_rate) exibidas como a API manda, sem zeros à direita.
 *  A unidade (fração ou %) não está documentada — não assumimos "%". */
export const fmtTaxa = (v: Money) => { const n = toNumber(v); return n == null || Number.isNaN(n) ? '—' : String(n); };
