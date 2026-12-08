import { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { api } from '../lib/api';
import { SyncButton } from '../components/SyncButton';
import { OrderDetails, StatusBadge } from '../components/OrderDetails';
import { useSyncStreamMutation } from '../hooks/useSyncStreamMutation';
import { ORDER_STATUS, STATUS_CARDS, fmtBRL, fmtCPF, fmtData, statusCor, statusLabel } from '../lib/orderStatus';
import type { EskolareOrder, OrdersPage as OrdersResponse } from '../types';

const PAGE_SIZE = 50;
export const SYNC_ORDERS_ENDPOINT = '/api/v1/eskolare/sync/orders/stream';
const INVALIDATE = ['orders'];

interface Filtros { status: string[]; cycle: string; search: string; dateFrom: string; dateTo: string; }
const FILTROS_VAZIOS: Filtros = { status: [], cycle: '', search: '', dateFrom: '', dateTo: '' };

const th: React.CSSProperties = { textAlign: 'left', padding: '8px 10px', borderBottom: '2px solid #ccc', whiteSpace: 'nowrap' };
const td: React.CSSProperties = { padding: '6px 10px', borderBottom: '1px solid #eee' };
const card: React.CSSProperties = { border: '1px solid #ddd', borderRadius: 6, padding: '10px 14px', minWidth: 120 };

/** Aba de orders: sync com progresso (SSE) + cards + filtros + tabela + drawer de detalhes. */
export function OrdersPage() {
  const [offset, setOffset] = useState(0);
  const [searchParams] = useSearchParams();
  // ?search=<nº do pedido> abre a aba já filtrada (link "Ver pedido" em Pagamentos)
  const [filtros, setFiltros] = useState<Filtros>({ ...FILTROS_VAZIOS, search: searchParams.get('search') ?? '' });
  const [selecionada, setSelecionada] = useState<EskolareOrder | null>(null);
  const sync = useSyncStreamMutation(SYNC_ORDERS_ENDPOINT, INVALIDATE);

  // Qualquer mudança de filtro volta para a 1ª página
  const mudar = (patch: Partial<Filtros>) => { setFiltros(f => ({ ...f, ...patch })); setOffset(0); };
  const alternarStatus = (s: string) =>
    mudar({ status: filtros.status.includes(s) ? filtros.status.filter(x => x !== s) : [...filtros.status, s] });

  const orders = useQuery({
    queryKey: ['orders', { offset, ...filtros }],
    queryFn: async () => {
      const params = {
        limit: PAGE_SIZE, offset,
        ...(filtros.status.length && { status: filtros.status }),
        ...(filtros.cycle && { cycle: filtros.cycle }),
        ...(filtros.search.trim() && { search: filtros.search.trim() }),
        ...(filtros.dateFrom && { date_from: filtros.dateFrom }),
        ...(filtros.dateTo && { date_to: filtros.dateTo }),
      };
      // indexes:null → status=a&status=b (formato que o FastAPI espera para list[str])
      const { data } = await api.get<OrdersResponse>('/api/v1/eskolare/orders', { params, paramsSerializer: { indexes: null } });
      return data;
    },
    placeholderData: keepPreviousData,
  });

  const resumo = orders.data?.resumo;
  const total = orders.data?.total ?? 0;
  const pagina = Math.floor(offset / PAGE_SIZE) + 1;
  const paginas = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <div style={{ padding: 24, fontFamily: 'system-ui' }}>
      <h1>🧾 Pedidos</h1>

      <div style={{ marginBottom: 16 }}>
        <SyncButton
          mutation={sync.mutation}
          progress={sync.progress}
          label="🔄 Sincronizar Pedidos"
          successLabel={(d) => `${d.total} pedidos processados, ${d.inseridos} gravados, ${d.erros} erros (${d.duracao_s}s)`}
        />
        <div style={{ fontSize: 13, color: '#666', marginTop: 6 }}>Última sync: {fmtData(resumo?.ultima_sync ?? null)}</div>
      </div>

      {/* Cards: visão geral (não depende dos filtros) */}
      <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', marginBottom: 20 }}>
        <div style={card}><div style={{ fontSize: 12, color: '#666' }}>Total</div><strong style={{ fontSize: 20 }}>{resumo?.total ?? '—'}</strong></div>
        {STATUS_CARDS.map(s => (
          <div key={s} style={{ ...card, borderLeft: `4px solid ${statusCor(s)}` }}>
            <div style={{ fontSize: 12, color: '#666' }}>{statusLabel(s)}</div>
            <strong style={{ fontSize: 20 }}>{resumo?.por_status[s] ?? 0}</strong>
          </div>
        ))}
      </div>

      {/* Filtros */}
      <fieldset style={{ border: '1px solid #eee', borderRadius: 6, marginBottom: 12, padding: 12 }}>
        <legend style={{ fontSize: 13, color: '#666' }}>Filtros</legend>
        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', marginBottom: 10 }}>
          {Object.keys(ORDER_STATUS).map(s => (
            <label key={s} style={{ fontSize: 13 }}>
              <input type="checkbox" checked={filtros.status.includes(s)} onChange={() => alternarStatus(s)} /> {statusLabel(s)}
            </label>
          ))}
        </div>
        <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'center', fontSize: 13 }}>
          <label>Ciclo: <input type="number" min={2000} max={2100} value={filtros.cycle} placeholder="2026"
            onChange={e => mudar({ cycle: e.target.value })} style={{ width: 80, padding: 4 }} /></label>
          <label>Busca: <input value={filtros.search} placeholder="nº do pedido ou cliente" maxLength={100}
            onChange={e => mudar({ search: e.target.value })} style={{ width: 220, padding: 4 }} /></label>
          <label>Criado de: <input type="date" value={filtros.dateFrom} onChange={e => mudar({ dateFrom: e.target.value })} /></label>
          <label>até: <input type="date" value={filtros.dateTo} onChange={e => mudar({ dateTo: e.target.value })} /></label>
          <button onClick={() => mudar(FILTROS_VAZIOS)}>Limpar</button>
          <span style={{ color: '#666' }}>{total} encontrados</span>
        </div>
      </fieldset>

      {orders.isLoading && <p>Carregando…</p>}
      {orders.isError && <p style={{ color: '#dc3545' }}>❌ {orders.error.message}</p>}

      {orders.data && (
        <>
          <table style={{ borderCollapse: 'collapse', width: '100%', fontSize: 14 }}>
            <thead>
              <tr>
                <th style={th}>Número</th><th style={th}>Cliente</th><th style={th}>CPF</th><th style={th}>Alunos</th>
                <th style={th}>Status</th><th style={th}>Total</th><th style={th}>Atualizado</th><th style={th}>Ações</th>
              </tr>
            </thead>
            <tbody>
              {orders.data.items.map(o => {
                const n = o.groups?.length ?? 0;
                return (
                  <tr key={o.eskolare_uid}>
                    <td style={td}>{o.order_number}</td>
                    <td style={td}>{o.customer_name ?? '—'}</td>
                    <td style={td}>{fmtCPF(o.customer_cpf)}</td>
                    <td style={td}>{n === 1 ? '1 aluno' : `${n} alunos`}</td>
                    <td style={td}><StatusBadge status={o.status} /></td>
                    <td style={{ ...td, textAlign: 'right' }}>{fmtBRL(o.total)}</td>
                    <td style={td}>{fmtData(o.date_updated)}</td>
                    <td style={td}><button onClick={() => setSelecionada(o)}>Detalhes</button></td>
                  </tr>
                );
              })}
              {orders.data.items.length === 0 && (
                <tr><td style={td} colSpan={8}>
                  {resumo?.total ? 'Nenhum pedido com esses filtros.' : 'Nenhum pedido sincronizado. Clique em “Sincronizar Pedidos”.'}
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

      {selecionada && <OrderDetails order={selecionada} onClose={() => setSelecionada(null)} />}
    </div>
  );
}
