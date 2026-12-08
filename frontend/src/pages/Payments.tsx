import { useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { api } from '../lib/api';
import { SyncButton } from '../components/SyncButton';
import { StatusBadge } from '../components/OrderDetails';
import { PaymentDetails } from '../components/PaymentDetails';
import { useSyncStreamMutation } from '../hooks/useSyncStreamMutation';
import { fmtBRL, fmtData } from '../lib/orderStatus';
import {
  PAYMENT_STATUS, PAYMENT_STATUS_CARDS, fmtParcelas, paymentStatusCor, paymentStatusLabel,
} from '../lib/paymentStatus';
import type { EskolarePayment, PaymentsPage as PaymentsResponse } from '../types';

const PAGE_SIZE = 50;
export const SYNC_PAYMENTS_ENDPOINT = '/api/v1/eskolare/sync/payments/stream';
const INVALIDATE = ['payments'];

interface Filtros { status: string[]; orderNumber: string; search: string; dateFrom: string; dateTo: string; }
const FILTROS_VAZIOS: Filtros = { status: [], orderNumber: '', search: '', dateFrom: '', dateTo: '' };

const th: React.CSSProperties = { textAlign: 'left', padding: '8px 10px', borderBottom: '2px solid #ccc', whiteSpace: 'nowrap' };
const td: React.CSSProperties = { padding: '6px 10px', borderBottom: '1px solid #eee' };
const card: React.CSSProperties = { border: '1px solid #ddd', borderRadius: 6, padding: '10px 14px', minWidth: 120 };

/** Aba de pagamentos: sync com progresso (SSE) + cards + filtros + tabela + drawer (mesmo padrão de Orders.tsx). */
export function PaymentsPage() {
  const [offset, setOffset] = useState(0);
  const [filtros, setFiltros] = useState<Filtros>(FILTROS_VAZIOS);
  const [selecionado, setSelecionado] = useState<EskolarePayment | null>(null);
  const sync = useSyncStreamMutation(SYNC_PAYMENTS_ENDPOINT, INVALIDATE);

  // Qualquer mudança de filtro volta para a 1ª página
  const mudar = (patch: Partial<Filtros>) => { setFiltros(f => ({ ...f, ...patch })); setOffset(0); };
  const alternarStatus = (s: string) =>
    mudar({ status: filtros.status.includes(s) ? filtros.status.filter(x => x !== s) : [...filtros.status, s] });

  const payments = useQuery({
    queryKey: ['payments', { offset, ...filtros }],
    queryFn: async () => {
      const params = {
        limit: PAGE_SIZE, offset,
        ...(filtros.status.length && { status: filtros.status }),
        ...(filtros.orderNumber.trim() && { order_number: filtros.orderNumber.trim() }),
        ...(filtros.search.trim() && { search: filtros.search.trim() }),
        ...(filtros.dateFrom && { date_from: filtros.dateFrom }),
        ...(filtros.dateTo && { date_to: filtros.dateTo }),
      };
      // indexes:null → status=a&status=b (formato que o FastAPI espera para list[str])
      const { data } = await api.get<PaymentsResponse>('/api/v1/eskolare/payments', { params, paramsSerializer: { indexes: null } });
      return data;
    },
    placeholderData: keepPreviousData,
  });

  const resumo = payments.data?.resumo;
  const total = payments.data?.total ?? 0;
  const pagina = Math.floor(offset / PAGE_SIZE) + 1;
  const paginas = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <div style={{ padding: 24, fontFamily: 'system-ui' }}>
      <h1>💳 Pagamentos</h1>

      <div style={{ marginBottom: 16 }}>
        <SyncButton
          mutation={sync.mutation}
          progress={sync.progress}
          label="🔄 Sincronizar Pagamentos"
          successLabel={(d) => `${d.total} pagamentos processados, ${d.inseridos} gravados, ${d.erros} erros (${d.duracao_s}s)`}
        />
        <div style={{ fontSize: 13, color: '#666', marginTop: 6 }}>Última sync: {fmtData(resumo?.ultima_sync ?? null)}</div>
      </div>

      {/* Cards: visão geral (não depende dos filtros) */}
      <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', marginBottom: 20 }}>
        <div style={card}><div style={{ fontSize: 12, color: '#666' }}>Total</div><strong style={{ fontSize: 20 }}>{resumo?.total ?? '—'}</strong></div>
        {PAYMENT_STATUS_CARDS.map(({ status, titulo }) => (
          <div key={status} style={{ ...card, borderLeft: `4px solid ${paymentStatusCor(status)}` }}>
            <div style={{ fontSize: 12, color: '#666' }}>{titulo}</div>
            <strong style={{ fontSize: 20 }}>{resumo?.por_status[status] ?? 0}</strong>
          </div>
        ))}
      </div>

      {/* Filtros */}
      <fieldset style={{ border: '1px solid #eee', borderRadius: 6, marginBottom: 12, padding: 12 }}>
        <legend style={{ fontSize: 13, color: '#666' }}>Filtros</legend>
        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', marginBottom: 10 }}>
          {Object.keys(PAYMENT_STATUS).map(s => (
            <label key={s} style={{ fontSize: 13 }}>
              <input type="checkbox" checked={filtros.status.includes(s)} onChange={() => alternarStatus(s)} /> {paymentStatusLabel(s)}
            </label>
          ))}
        </div>
        <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'center', fontSize: 13 }}>
          <label>Pedido: <input value={filtros.orderNumber} placeholder="968638755991-01" maxLength={100}
            onChange={e => mudar({ orderNumber: e.target.value })} style={{ width: 150, padding: 4 }} /></label>
          <label>Busca: <input value={filtros.search} placeholder="código, tipo ou pedido" maxLength={100}
            onChange={e => mudar({ search: e.target.value })} style={{ width: 200, padding: 4 }} /></label>
          <label>Pago de: <input type="date" value={filtros.dateFrom} onChange={e => mudar({ dateFrom: e.target.value })} /></label>
          <label>até: <input type="date" value={filtros.dateTo} onChange={e => mudar({ dateTo: e.target.value })} /></label>
          <button onClick={() => mudar(FILTROS_VAZIOS)}>Limpar</button>
          <span style={{ color: '#666' }}>{total} encontrados</span>
        </div>
      </fieldset>

      {payments.isLoading && <p>Carregando…</p>}
      {payments.isError && <p style={{ color: '#dc3545' }}>❌ {payments.error.message}</p>}

      {payments.data && (
        <>
          <table style={{ borderCollapse: 'collapse', width: '100%', fontSize: 14 }}>
            <thead>
              <tr>
                <th style={th}>Código</th><th style={th}>Tipo</th><th style={th}>Pedido</th><th style={th}>Status</th>
                <th style={th}>Forma</th><th style={th}>Parcelas</th><th style={th}>Total</th><th style={th}>Pago em</th><th style={th} />
              </tr>
            </thead>
            <tbody>
              {payments.data.items.map(p => (
                <tr key={p.eskolare_uid} onClick={() => setSelecionado(p)} style={{ cursor: 'pointer' }}
                    title="Ver detalhes">
                  <td style={{ ...td, fontFamily: 'monospace' }}>{p.code ?? '—'}</td>
                  <td style={td}>{p.label || 'Pagamento'}</td>
                  <td style={td}>{p.order_number ?? '—'}</td>
                  <td style={td}><StatusBadge status={p.status} label={paymentStatusLabel(p.status)} cor={paymentStatusCor(p.status)} /></td>
                  <td style={td}>{p.payment_method?.name ?? '—'}</td>
                  <td style={td}>{fmtParcelas(p.installments, p.installment_amount)}</td>
                  <td style={{ ...td, textAlign: 'right' }}>{fmtBRL(p.amount)}</td>
                  <td style={td}>{fmtData(p.date_paid)}</td>
                  <td style={{ ...td, color: '#999' }}>›</td>
                </tr>
              ))}
              {payments.data.items.length === 0 && (
                <tr><td style={td} colSpan={9}>
                  {resumo?.total ? 'Nenhum pagamento com esses filtros.' : 'Nenhum pagamento sincronizado. Clique em “Sincronizar Pagamentos”.'}
                </td></tr>
              )}
            </tbody>
          </table>

          <div style={{ display: 'flex', gap: 12, alignItems: 'center', marginTop: 12 }}>
            <button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>‹ Anterior</button>
            <span>Página {pagina} de {paginas}</span>
            <button disabled={pagina >= paginas} onClick={() => setOffset(offset + PAGE_SIZE)}>Próxima ›</button>
          </div>
        </>
      )}

      {selecionado && <PaymentDetails payment={selecionado} onClose={() => setSelecionado(null)} />}
    </div>
  );
}
