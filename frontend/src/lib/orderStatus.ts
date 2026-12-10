import type { Money } from '../types';
import type { Tom } from './tons';

/** Status de order da Eskolare → rótulo pt-BR + tom do badge. Fonte única (filtros, tabela, painel). */
export const ORDER_STATUS: Record<string, { label: string; tom: Tom }> = {
  'order-created':    { label: 'Criado',             tom: 'cinza' },
  'payment-pending':  { label: 'Pagamento pendente', tom: 'ambar' },
  'payment-approved': { label: 'Pagamento aprovado', tom: 'verde' },
  'invoiced':         { label: 'Faturado',           tom: 'azul' },
  'delivered':        { label: 'Entregue',           tom: 'ciano' },
  'canceled':         { label: 'Cancelado',          tom: 'cinza' },
  'reversed':         { label: 'Estornado',          tom: 'vermelho' },
};

export const statusLabel = (s: string) => ORDER_STATUS[s]?.label ?? s;
export const statusTom = (s: string): Tom => ORDER_STATUS[s]?.tom ?? 'cinza';

// --- formatação -----------------------------------------------------------------
const brl = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' });

export const toNumber = (v: Money) => (v == null || v === '' ? null : Number(v));
export const fmtBRL = (v: Money) => { const n = toNumber(v); return n == null || Number.isNaN(n) ? '—' : brl.format(n); };
export const fmtData = (iso: string | null) => (iso ? new Date(iso).toLocaleString('pt-BR') : '—');
/** Data curta das tabelas (ano com 2 dígitos, sem segundos). A completa vai no `title`. */
export const fmtDataCurta = (iso: string | null) =>
  (iso ? new Date(iso).toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', year: '2-digit', hour: '2-digit', minute: '2-digit' }).replace(',', '') : '—');
export const fmtCPF = (cpf: string | null) =>
  cpf && /^\d{11}$/.test(cpf) ? cpf.replace(/(\d{3})(\d{3})(\d{3})(\d{2})/, '$1.$2.$3-$4') : cpf ?? '—';
