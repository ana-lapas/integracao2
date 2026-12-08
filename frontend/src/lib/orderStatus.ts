import type { Money } from '../types';

/** Status de order da Eskolare → rótulo pt-BR + cor do badge. Fonte única (filtros, cards, tabela). */
export const ORDER_STATUS: Record<string, { label: string; cor: string }> = {
  'order-created':    { label: 'Criado',             cor: '#6c757d' },
  'payment-pending':  { label: 'Pagamento pendente', cor: '#b8860b' },
  'payment-approved': { label: 'Pagamento aprovado', cor: '#28a745' },
  'invoiced':         { label: 'Faturado',           cor: '#1f6feb' },
  'delivered':        { label: 'Entregue',           cor: '#17a2b8' },
  'canceled':         { label: 'Cancelado',          cor: '#868e96' },
  'reversed':         { label: 'Estornado',          cor: '#dc3545' },
};

/** Status exibidos nos cards do topo (SPEC_ORDERS.md). */
export const STATUS_CARDS = ['payment-approved', 'invoiced', 'delivered', 'canceled', 'reversed'];

export const statusLabel = (s: string) => ORDER_STATUS[s]?.label ?? s;
export const statusCor = (s: string) => ORDER_STATUS[s]?.cor ?? '#495057';

// --- formatação -----------------------------------------------------------------
const brl = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' });

export const toNumber = (v: Money) => (v == null || v === '' ? null : Number(v));
export const fmtBRL = (v: Money) => { const n = toNumber(v); return n == null || Number.isNaN(n) ? '—' : brl.format(n); };
export const fmtData = (iso: string | null) => (iso ? new Date(iso).toLocaleString('pt-BR') : '—');
export const fmtCPF = (cpf: string | null) =>
  cpf && /^\d{11}$/.test(cpf) ? cpf.replace(/(\d{3})(\d{3})(\d{3})(\d{2})/, '$1.$2.$3-$4') : cpf ?? '—';
