import { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { api } from '../lib/api';
import { SyncButton } from '../components/SyncButton';
import { OrderDetails, StatusBadge } from '../components/OrderDetails';
import { Botao, CardResumo, Chip, Paginacao } from '../components/ui';
import { useSyncStreamMutation } from '../hooks/useSyncStreamMutation';
import { mensagemErro } from '../lib/apiError';
import { ui } from '../lib/estilos';
import { ORDER_STATUS, STATUS_CARDS, fmtBRL, fmtCPF, fmtData, statusCor, statusLabel } from '../lib/orderStatus';
import type { EskolareOrder, OrdersPage as OrdersResponse } from '../types';

const PAGE_SIZE = 50;
export const SYNC_ORDERS_ENDPOINT = '/api/v1/eskolare/sync/orders/stream';
const INVALIDATE = ['orders'];

interface Filtros { status: string[]; cycle: string; search: string; dateFrom: string; dateTo: string; }
const FILTROS_VAZIOS: Filtros = { status: [], cycle: '', search: '', dateFrom: '', dateTo: '' };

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

  return (
    <div className={ui.pagina}>
      <h1 className={ui.titulo}>🧾 Pedidos</h1>

      <div className="mb-4">
        <SyncButton
          mutation={sync.mutation}
          progress={sync.progress}
          label="🔄 Sincronizar Pedidos"
          successLabel={(d) => `${d.total} pedidos processados, ${d.inseridos} gravados, ${d.erros} erros (${d.duracao_s}s)`}
        />
        <div className="mt-1.5 text-[13px] text-slate-500">Última sync: {fmtData(resumo?.ultima_sync ?? null)}</div>
      </div>

      {/* Cards: visão geral (não depende dos filtros) */}
      <div className="mb-5 flex flex-wrap gap-3">
        <CardResumo titulo="Total" valor={resumo?.total ?? '—'} />
        {STATUS_CARDS.map(s => <CardResumo key={s} titulo={statusLabel(s)} valor={resumo?.por_status[s] ?? 0} cor={statusCor(s)} />)}
      </div>

      {/* Filtros */}
      <div className={`${ui.card} mb-4`}>
        <div className="mb-3 flex flex-wrap gap-2" role="group" aria-label="Filtrar por status">
          {Object.keys(ORDER_STATUS).map(s => (
            <Chip key={s} ativo={filtros.status.includes(s)} onClick={() => alternarStatus(s)}>{statusLabel(s)}</Chip>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-3 text-[13px] text-slate-600">
          <label>Ciclo: <input type="number" min={2000} max={2100} value={filtros.cycle} placeholder="2026"
            onChange={e => mudar({ cycle: e.target.value })} className={`${ui.input} w-24`} /></label>
          <label>Busca: <input value={filtros.search} placeholder="nº do pedido ou cliente" maxLength={100}
            onChange={e => mudar({ search: e.target.value })} className={`${ui.input} w-56`} /></label>
          <label>Criado de: <input type="date" value={filtros.dateFrom} onChange={e => mudar({ dateFrom: e.target.value })} className={ui.input} /></label>
          <label>até: <input type="date" value={filtros.dateTo} onChange={e => mudar({ dateTo: e.target.value })} className={ui.input} /></label>
          <Botao onClick={() => mudar(FILTROS_VAZIOS)}>Limpar</Botao>
          <span>{total} encontrados</span>
        </div>
      </div>

      {orders.isLoading && <p>Carregando…</p>}
      {orders.isError && <p className={ui.erro}>❌ {mensagemErro(orders.error)}</p>}

      {orders.data && (
        <>
          <div className={ui.tabelaBox}>
            <table className={ui.tabela}>
              <thead>
                <tr>
                  <th className={ui.th}>Número</th><th className={ui.th}>Cliente</th><th className={ui.th}>CPF</th><th className={ui.th}>Alunos</th>
                  <th className={ui.th}>Status</th><th className={`${ui.th} text-right!`}>Total</th><th className={ui.th}>Atualizado</th><th className={ui.th}>Ações</th>
                </tr>
              </thead>
              <tbody>
                {orders.data.items.map(o => {
                  const n = o.groups?.length ?? 0;
                  return (
                    <tr key={o.eskolare_uid} className={ui.linha}>
                      <td className={ui.td}>{o.order_number}</td>
                      <td className={ui.td}>{o.customer_name ?? '—'}</td>
                      <td className={ui.td}>{fmtCPF(o.customer_cpf)}</td>
                      <td className={ui.td}>{n === 1 ? '1 aluno' : `${n} alunos`}</td>
                      <td className={ui.td}><StatusBadge status={o.status} /></td>
                      <td className={`${ui.td} text-right`}>{fmtBRL(o.total)}</td>
                      <td className={ui.td}>{fmtData(o.date_updated)}</td>
                      <td className={ui.td}><Botao onClick={() => setSelecionada(o)}>Detalhes</Botao></td>
                    </tr>
                  );
                })}
                {orders.data.items.length === 0 && (
                  <tr><td className={ui.td} colSpan={8}>
                    {resumo?.total ? 'Nenhum pedido com esses filtros.' : 'Nenhum pedido sincronizado. Clique em “Sincronizar Pedidos”.'}
                  </td></tr>
                )}
              </tbody>
            </table>
          </div>
          <Paginacao offset={offset} total={total} tamanho={PAGE_SIZE} onChange={setOffset} />
        </>
      )}

      {selecionada && <OrderDetails order={selecionada} onClose={() => setSelecionada(null)} />}
    </div>
  );
}
