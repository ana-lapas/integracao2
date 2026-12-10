import { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { ReceiptText } from 'lucide-react';
import { api } from '../lib/api';
import { AcoesLinha } from '../components/AcoesLinha';
import { BarraFiltros, CampoBusca, CampoFiltro, Periodo } from '../components/BarraFiltros';
import { SyncEskolare } from '../components/BotoesSync';
import { BulkActionBar } from '../components/BulkActionBar';
import { EscolherPagamentos } from '../components/EscolherPagamentos';
import { IdentidadeModal } from '../components/IdentidadeModal';
import { OrderDetails, StatusBadge } from '../components/OrderDetails';
import { Cabecalho, CardResumo, Chip, EnvioBadge, Paginacao } from '../components/ui';
import { useEnvioContaAzul } from '../hooks/useEnvioContaAzul';
import { useSyncPedidos } from '../hooks/useSyncEskolare';
import { mensagemErro } from '../lib/apiError';
import { acoesDoPedido, envioDoPedido } from '../lib/envioStatus';
import { ui } from '../lib/estilos';
import { ORDER_STATUS, STATUS_CARDS, fmtBRL, fmtCPF, fmtData, statusCor, statusLabel } from '../lib/orderStatus';
import type { EskolareOrder, OrdersPage as OrdersResponse } from '../types';

const PAGE_SIZE = 50;

interface Filtros { status: string[]; cycle: string; search: string; dateFrom: string; dateTo: string; }
const FILTROS_VAZIOS: Filtros = { status: [], cycle: '', search: '', dateFrom: '', dateTo: '' };

/** Aba de pedidos. Enviar/ignorar um pedido age sobre todos os pagamentos autorizados dele. */
export function OrdersPage() {
  const [offset, setOffset] = useState(0);
  const [searchParams] = useSearchParams();
  // ?search=<nº do pedido> abre a aba já filtrada (link "Ver pedido" em Pagamentos)
  const [filtros, setFiltros] = useState<Filtros>({ ...FILTROS_VAZIOS, search: searchParams.get('search') ?? '' });
  const [aberto, setAberto] = useState<EskolareOrder | null>(null);
  const [editando, setEditando] = useState<string | null>(null);
  const [escolhendo, setEscolhendo] = useState<string | null>(null);
  const sync = useSyncPedidos();
  const envio = useEnvioContaAzul(['pedido', 'pedidos']);

  // Mudar filtro volta à 1ª página e limpa a seleção (não enviar o que saiu da vista)
  const mudar = (patch: Partial<Filtros>) => { setFiltros(f => ({ ...f, ...patch })); setOffset(0); envio.limpar(); };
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
  const linhas = (orders.data?.items ?? []).map(o => ({ o, id: o.eskolare_uid, acoes: acoesDoPedido(o) }));
  const enviaveis = linhas.flatMap(l => l.acoes.enviar ?? []);

  return (
    <div className={ui.pagina}>
      <Cabecalho icone={ReceiptText} titulo="Pedidos"
        descricao="Pedidos baixados da Eskolare. Enviar cria as entradas em aberto no Conta Azul, uma por pagamento autorizado.">
        <SyncEskolare mutation={sync.mutation} progress={sync.progress} ultima={fmtData(resumo?.ultima_sync ?? null)}
          resumo={d => `${d.total} pedidos processados, ${d.inseridos} gravados, ${d.erros} erros.`} />
      </Cabecalho>

      {/* Cards: visão geral (não depende dos filtros) */}
      <div className="mb-5 flex flex-wrap gap-3">
        <CardResumo titulo="Total" valor={resumo?.total ?? '—'} />
        {STATUS_CARDS.map(s => <CardResumo key={s} titulo={statusLabel(s)} valor={resumo?.por_status[s] ?? 0} cor={statusCor(s)} />)}
      </div>

      <BarraFiltros total={total} ativo={JSON.stringify(filtros) !== JSON.stringify(FILTROS_VAZIOS)} onLimpar={() => mudar(FILTROS_VAZIOS)}
        chips={Object.keys(ORDER_STATUS).map(s => (
          <Chip key={s} ativo={filtros.status.includes(s)} onClick={() => alternarStatus(s)}>{statusLabel(s)}</Chip>
        ))}>
        <CampoBusca valor={filtros.search} placeholder="Nº do pedido ou cliente" onChange={search => mudar({ search })} />
        <CampoFiltro label="Ciclo" className="w-24" type="number" min={2000} max={2100} value={filtros.cycle} placeholder="2026"
          onChange={e => mudar({ cycle: e.target.value })} />
        <Periodo label="Criado em" de={filtros.dateFrom} ate={filtros.dateTo} onChange={mudar} />
      </BarraFiltros>

      {orders.isLoading && <p>Carregando…</p>}
      {orders.isError && <p className={ui.erro}>{mensagemErro(orders.error)}</p>}

      {orders.data && (
        <>
          <div className={ui.tabelaBox}>
            <table className={ui.tabela}>
              <thead>
                <tr>
                  <th className={ui.th}>
                    <input type="checkbox" aria-label="Selecionar todos desta página" disabled={!enviaveis.length || envio.ocupado}
                      checked={enviaveis.length > 0 && enviaveis.every(l => envio.marcados.has(l.id))}
                      onChange={e => envio.marcar(enviaveis, e.target.checked)} />
                  </th>
                  <th className={ui.th}>Número</th><th className={ui.th}>Cliente</th><th className={ui.th}>CPF</th><th className={ui.th}>Alunos</th>
                  <th className={ui.th}>Status</th><th className={`${ui.th} text-right!`}>Total</th><th className={ui.th}>Atualizado</th>
                  <th className={ui.th}>Envio ao CA</th><th className={`${ui.th} text-right!`}>Ações</th>
                </tr>
              </thead>
              <tbody>
                {linhas.map(({ o, id, acoes }) => {
                  const n = o.groups?.length ?? 0;
                  return (
                    <tr key={id} onClick={() => setAberto(o)} className={`${ui.linha} cursor-pointer ${envio.marcados.has(id) ? 'bg-blue-50' : ''}`}>
                      <td className={ui.td} onClick={e => e.stopPropagation()} title={acoes.motivo ?? undefined}>
                        <input type="checkbox" aria-label={`Selecionar ${o.order_number}`} checked={envio.marcados.has(id)}
                          disabled={!acoes.enviar || envio.ocupado} onChange={e => acoes.enviar && envio.marcar([acoes.enviar], e.target.checked)} />
                      </td>
                      <td className={`${ui.td} whitespace-nowrap`}>{o.order_number}</td>
                      <td className={ui.td}>{o.customer_name ?? '—'}</td>
                      <td className={`${ui.td} whitespace-nowrap`}>{fmtCPF(o.customer_cpf)}</td>
                      <td className={ui.td}>{n === 1 ? '1 aluno' : `${n} alunos`}</td>
                      <td className={ui.td}><StatusBadge status={o.status} /></td>
                      <td className={`${ui.td} text-right whitespace-nowrap`}>{fmtBRL(o.total)}</td>
                      <td className={`${ui.td} whitespace-nowrap`}>{fmtData(o.date_updated)}</td>
                      <td className={ui.td}><EnvioBadge status={envioDoPedido(o)} /></td>
                      <td className={ui.td}>
                        <AcoesLinha onDetalhes={() => setAberto(o)} onEditar={() => setEditando(id)} envio={{
                          acoes, ocupado: envio.ocupado,
                          onEnviar: () => { if (acoes.escolher) setEscolhendo(id); else if (acoes.enviar) envio.enviar([acoes.enviar]); },
                          onIgnorar: () => envio.ignorar({ id, uids: acoes.ignorar }, o.order_number),
                          onRestaurar: () => envio.restaurar({ id, uids: acoes.restaurar }),
                        }} />
                      </td>
                    </tr>
                  );
                })}
                {linhas.length === 0 && (
                  <tr><td className={ui.td} colSpan={10}>
                    {resumo?.total ? 'Nenhum pedido com esses filtros.' : 'Nenhum pedido. Clique em “Sincronizar Eskolare”.'}
                  </td></tr>
                )}
              </tbody>
            </table>
          </div>
          <Paginacao offset={offset} total={total} tamanho={PAGE_SIZE} onChange={setOffset} />
        </>
      )}

      <BulkActionBar envio={envio} />
      {aberto && <OrderDetails order={aberto} onClose={() => setAberto(null)} />}
      {escolhendo && <EscolherPagamentos orderUid={escolhendo} onClose={() => setEscolhendo(null)} />}
      {editando && <IdentidadeModal alvo={{ origem: 'orders', uid: editando }} onClose={() => setEditando(null)} />}
    </div>
  );
}
