import { useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { CreditCard } from 'lucide-react';
import { api } from '../lib/api';
import { AcoesLinha } from '../components/AcoesLinha';
import { BarraFiltros, CampoBusca, CampoFiltro, Periodo } from '../components/BarraFiltros';
import { SyncEskolare } from '../components/BotoesSync';
import { BulkActionBar } from '../components/BulkActionBar';
import { IdentidadeModal } from '../components/IdentidadeModal';
import { StatusBadge } from '../components/OrderDetails';
import { PaymentDetails } from '../components/PaymentDetails';
import { Cabecalho, CardResumo, Chip, EnvioBadge, Paginacao } from '../components/ui';
import { useEnvioContaAzul } from '../hooks/useEnvioContaAzul';
import { useSyncPagamentos } from '../hooks/useSyncEskolare';
import { mensagemErro } from '../lib/apiError';
import { acoesDoPagamento } from '../lib/envioStatus';
import { ui } from '../lib/estilos';
import { fmtBRL, fmtData } from '../lib/orderStatus';
import {
  PAYMENT_STATUS, PAYMENT_STATUS_CARDS, fmtParcelas, paymentStatusCor, paymentStatusLabel,
} from '../lib/paymentStatus';
import type { EskolarePayment, PaymentsPage as PaymentsResponse } from '../types';

const PAGE_SIZE = 50;

interface Filtros { status: string[]; orderNumber: string; search: string; dateFrom: string; dateTo: string; ignorados: boolean; }
const FILTROS_VAZIOS: Filtros = { status: [], orderNumber: '', search: '', dateFrom: '', dateTo: '', ignorados: false };

/** Aba de pagamentos: baixar da Eskolare, filtros, ações por linha e envio em massa ao Conta Azul. */
export function PaymentsPage() {
  const [offset, setOffset] = useState(0);
  const [filtros, setFiltros] = useState<Filtros>(FILTROS_VAZIOS);
  const [aberto, setAberto] = useState<EskolarePayment | null>(null);
  const [editando, setEditando] = useState<string | null>(null);
  const sync = useSyncPagamentos();
  const envio = useEnvioContaAzul(['pagamento', 'pagamentos']);

  // Mudar filtro volta à 1ª página e limpa a seleção (não enviar o que saiu da vista)
  const mudar = (patch: Partial<Filtros>) => { setFiltros(f => ({ ...f, ...patch })); setOffset(0); envio.limpar(); };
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
        ...(filtros.ignorados && { ignorados: true }),
      };
      // indexes:null → status=a&status=b (formato que o FastAPI espera para list[str])
      const { data } = await api.get<PaymentsResponse>('/api/v1/eskolare/payments', { params, paramsSerializer: { indexes: null } });
      return data;
    },
    placeholderData: keepPreviousData,
  });

  const resumo = payments.data?.resumo;
  const total = payments.data?.total ?? 0;
  // Ignorar/restaurar os últimos itens pode esvaziar a página atual
  if (payments.data && !payments.isPlaceholderData && offset > 0 && offset >= total) {
    setOffset(Math.max(0, Math.ceil(total / PAGE_SIZE) - 1) * PAGE_SIZE);
  }
  const linhas = (payments.data?.items ?? []).map(p => ({ p, id: p.eskolare_uid, acoes: acoesDoPagamento(p) }));
  const enviaveis = linhas.filter(l => l.acoes.enviar.length).map(l => ({ id: l.id, uids: l.acoes.enviar }));

  return (
    <div className={ui.pagina}>
      <Cabecalho icone={CreditCard} titulo="Pagamentos"
        descricao="Pagamentos baixados da Eskolare. Revise a identidade, ignore o que não deve ir e envie os escolhidos ao Conta Azul.">
        <SyncEskolare mutation={sync.mutation} progress={sync.progress} ultima={fmtData(resumo?.ultima_sync ?? null)}
          resumo={d => `${d.total} pagamentos processados, ${d.inseridos} gravados, ${d.erros} erros.`} />
      </Cabecalho>

      {/* Cards: visão geral (não depende dos filtros) */}
      <div className="mb-5 flex flex-wrap gap-3">
        <CardResumo titulo="Total" valor={resumo?.total ?? '—'} />
        {PAYMENT_STATUS_CARDS.map(({ status, titulo }) => (
          <CardResumo key={status} titulo={titulo} valor={resumo?.por_status[status] ?? 0} cor={paymentStatusCor(status)} />
        ))}
      </div>

      <BarraFiltros total={total} ativo={JSON.stringify(filtros) !== JSON.stringify(FILTROS_VAZIOS)} onLimpar={() => mudar(FILTROS_VAZIOS)}
        chips={<>
          {Object.keys(PAYMENT_STATUS).map(s => (
            <Chip key={s} ativo={filtros.status.includes(s)} onClick={() => alternarStatus(s)}>{paymentStatusLabel(s)}</Chip>
          ))}
          <Chip ativo={filtros.ignorados} onClick={() => mudar({ ignorados: !filtros.ignorados })}>Mostrar ignorados</Chip>
        </>}>
        <CampoBusca valor={filtros.search} placeholder="Código, tipo ou pedido" onChange={search => mudar({ search })} />
        <CampoFiltro label="Nº do pedido" className="w-44" value={filtros.orderNumber} placeholder="968638755991-01" maxLength={100}
          onChange={e => mudar({ orderNumber: e.target.value })} />
        <Periodo label="Pago em" de={filtros.dateFrom} ate={filtros.dateTo} onChange={mudar} />
      </BarraFiltros>

      {payments.isLoading && <p>Carregando…</p>}
      {payments.isError && <p className={ui.erro}>{mensagemErro(payments.error)}</p>}

      {payments.data && (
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
                  <th className={ui.th}>Código</th><th className={ui.th}>Cliente</th><th className={ui.th}>Tipo</th>
                  <th className={ui.th}>Pedido</th><th className={ui.th}>Status</th><th className={ui.th}>Forma</th>
                  <th className={ui.th}>Parcelas</th><th className={`${ui.th} text-right!`}>Total</th><th className={ui.th}>Pago em</th>
                  <th className={ui.th}>Envio ao CA</th><th className={`${ui.th} text-right!`}>Ações</th>
                </tr>
              </thead>
              <tbody>
                {linhas.map(({ p, id, acoes }) => (
                  <tr key={id} onClick={() => setAberto(p)} className={`${ui.linha} cursor-pointer ${envio.marcados.has(id) ? 'bg-blue-50' : ''}`}>
                    <td className={ui.td} onClick={e => e.stopPropagation()} title={acoes.motivo ?? undefined}>
                      <input type="checkbox" aria-label={`Selecionar ${p.code ?? id}`} checked={envio.marcados.has(id)}
                        disabled={!acoes.enviar.length || envio.ocupado} onChange={e => envio.marcar([{ id, uids: acoes.enviar }], e.target.checked)} />
                    </td>
                    <td className={`${ui.td} font-mono whitespace-nowrap`}>{p.code ?? '—'}</td>
                    <td className={ui.td}>{p.customer_name ?? '—'}</td>
                    <td className={ui.td}>{p.label || 'Pagamento'}</td>
                    <td className={`${ui.td} whitespace-nowrap`}>{p.order_number ?? '—'}</td>
                    <td className={ui.td}><StatusBadge status={p.status} label={paymentStatusLabel(p.status)} cor={paymentStatusCor(p.status)} /></td>
                    <td className={ui.td}>{p.payment_method?.name ?? '—'}</td>
                    <td className={`${ui.td} whitespace-nowrap`}>{fmtParcelas(p.installments, p.installment_amount)}</td>
                    <td className={`${ui.td} text-right whitespace-nowrap`}>{fmtBRL(p.amount)}</td>
                    <td className={`${ui.td} whitespace-nowrap`}>{fmtData(p.date_paid)}</td>
                    <td className={ui.td}><EnvioBadge status={p.status_envio} title={p.mensagem_erro ?? undefined} /></td>
                    <td className={ui.td}>
                      <AcoesLinha onDetalhes={() => setAberto(p)} onEditar={() => setEditando(id)} envio={{
                        acoes, ocupado: envio.ocupado,
                        onEnviar: () => envio.enviar([{ id, uids: acoes.enviar }]),
                        onIgnorar: () => envio.ignorar({ id, uids: acoes.ignorar }, p.code ?? ''),
                        onRestaurar: () => envio.restaurar({ id, uids: acoes.restaurar }),
                      }} />
                    </td>
                  </tr>
                ))}
                {linhas.length === 0 && (
                  <tr><td className={ui.td} colSpan={12}>
                    {resumo?.total ? 'Nenhum pagamento com esses filtros.' : 'Nenhum pagamento. Clique em “Sincronizar Eskolare”.'}
                  </td></tr>
                )}
              </tbody>
            </table>
          </div>
          <Paginacao offset={offset} total={total} tamanho={PAGE_SIZE} onChange={setOffset} />
        </>
      )}

      <BulkActionBar envio={envio} />
      {aberto && <PaymentDetails payment={aberto} onClose={() => setAberto(null)} />}
      {editando && <IdentidadeModal alvo={{ origem: 'payments', uid: editando }} onClose={() => setEditando(null)} />}
    </div>
  );
}
