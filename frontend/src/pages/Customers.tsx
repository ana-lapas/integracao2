import { useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { api } from '../lib/api';
import { SyncButton } from '../components/SyncButton';
import { useSyncStreamMutation } from '../hooks/useSyncStreamMutation';
import type { CustomersPage as CustomersResponse } from '../types';

const PAGE_SIZE = 50;
export const SYNC_CUSTOMERS_ENDPOINT = '/api/v1/eskolare/sync/customers/stream';
const INVALIDATE = ['customers'];

const th: React.CSSProperties = { textAlign: 'left', padding: '8px 10px', borderBottom: '2px solid #ccc' };
const td: React.CSSProperties = { padding: '6px 10px', borderBottom: '1px solid #eee' };
const fmtData = (iso: string | null) => (iso ? new Date(iso).toLocaleString('pt-BR') : '—');

/** Aba de customers: sync com progresso (SSE) + listagem paginada do banco. */
export function CustomersPage() {
  const [offset, setOffset] = useState(0);
  const [status, setStatus] = useState('');
  const sync = useSyncStreamMutation(SYNC_CUSTOMERS_ENDPOINT, INVALIDATE);

  const customers = useQuery({
    queryKey: ['customers', { offset, status }],
    queryFn: async () => {
      const params = { limit: PAGE_SIZE, offset, ...(status && { status }) };
      const { data } = await api.get<CustomersResponse>('/api/v1/eskolare/customers', { params });
      return data;
    },
    placeholderData: keepPreviousData,
  });

  const total = customers.data?.total ?? 0;
  const pagina = Math.floor(offset / PAGE_SIZE) + 1;
  const paginas = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <div style={{ padding: 24, fontFamily: 'system-ui' }}>
      <h1>👥 Clientes</h1>

      <div style={{ marginBottom: 24 }}>
        <SyncButton
          mutation={sync.mutation}
          progress={sync.progress}
          label="🔄 Sincronizar"
          successLabel={(d) => `${d.total} clientes, ${d.inseridos} inseridos, ${d.erros} erros (${d.duracao_s}s)`}
        />
      </div>

      <div style={{ display: 'flex', gap: 12, alignItems: 'center', marginBottom: 12 }}>
        <label>
          Status:{' '}
          <input
            value={status}
            onChange={(e) => { setStatus(e.target.value.trim()); setOffset(0); }}
            placeholder="ex: active"
            style={{ padding: 4 }}
          />
        </label>
        <span style={{ color: '#666' }}>{total} encontrados</span>
      </div>

      {customers.isLoading && <p>Carregando…</p>}
      {customers.isError && <p style={{ color: '#dc3545' }}>❌ {customers.error.message}</p>}

      {customers.data && (
        <>
          <table style={{ borderCollapse: 'collapse', width: '100%', fontSize: 14 }}>
            <thead>
              <tr>
                <th style={th}>Nome</th><th style={th}>E-mail</th><th style={th}>CPF</th>
                <th style={th}>Status</th><th style={th}>Sincronizado em</th>
              </tr>
            </thead>
            <tbody>
              {customers.data.items.map((c) => (
                <tr key={c.eskolare_uid}>
                  <td style={td}>{c.full_name ?? '—'}</td>
                  <td style={td}>{c.email ?? '—'}</td>
                  <td style={td}>{c.tax_document ?? '—'}</td>
                  <td style={td}>{c.status ?? '—'}</td>
                  <td style={td}>{fmtData(c.sincronizado_em)}</td>
                </tr>
              ))}
              {customers.data.items.length === 0 && (
                <tr><td style={td} colSpan={5}>Nenhum cliente. Clique em “Sincronizar”.</td></tr>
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
    </div>
  );
}
