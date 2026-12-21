import { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { CreditCard } from 'lucide-react';
import { api } from '../lib/api';
import { AcoesLinha } from '../components/AcoesLinha';
import { BarraFiltros, CampoBusca, CampoFiltro, Periodo } from '../components/BarraFiltros';
import { SyncEskolare } from '../components/BotoesSync';
import { BulkActionBar } from '../components/BulkActionBar';
import { EsqueletoTabela } from '../components/Esqueleto';
import { FaixaKpis } from '../components/FaixaKpis';
import { IdentidadeModal } from '../components/IdentidadeModal';
import { StatusBadge } from '../components/OrderDetails';
import { PaymentDetails } from '../components/PaymentDetails';
import { Badge, Cabecalho, Chip, EnvioBadge, Paginacao, Tabela } from '../components/ui';
import { useEnvioContaAzul } from '../hooks/useEnvioContaAzul';
import { useSyncPagamentos } from '../hooks/useSyncEskolare';
import { mensagemErro } from '../lib/apiError';
import { acoesDoPagamento } from '../lib/envioStatus';
import { ui } from '../lib/estilos';
import { kpis } from '../lib/kpis';
import { fmtBRL, fmtData, fmtDataCurta } from '../lib/orderStatus';
import { PAYMENT_STATUS, fmtParcelas, paymentStatusLabel, paymentStatusTom } from '../lib/paymentStatus';
import type { EskolarePayment, PaymentsPage as PaymentsResponse } from '../types';

const PAGE_SIZE = 50;

/** RN-02: parcelas baixadas (quando a Eskolare saca) sobre o total do pagamento. */
function BaixaBadge({ b }: { b: EskolarePayment['baixas'] }) {
  if (!b?.total) return <span className="text-slate-400" title="Sem transações da Eskolare ainda">—</span>;
  if (b.falhas) return <Badge tom="vermelho" title="Falha ou para verificar no Conta Azul">{b.feitas}/{b.total} · revisar</Badge>;
  return <Badge tom={b.feitas === b.total ? 'verde' : b.feitas ? 'azul' : 'cinza'} title="Parcelas baixadas">{b.feitas}/{b.total}</Badge>;
}

interface Filtros { status: string[]; orderNumber: string; search: string; dateFrom: string; dateTo: string; ignorados: boolean; }
const FILTROS_VAZIOS: Filtros = { status: [], orderNumber: '', search: '', dateFrom: '', dateTo: '', ignorados: false };

/** Aba de pagamentos: baixar da Eskolare, filtros, ações por linha e envio em massa ao Conta Azul. */
export function PaymentsPage() {
  const [offset, setOffset] = useState(0);
  const [searchParams] = useSearchParams();   // ?search= vindo de outra tela (ex.: painel da Conciliação)
  const [filtros, setFiltros] = useState<Filtros>({ ...FILTROS_VAZIOS, search: searchParams.get('search') ?? '' });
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
  const enviaveis = linhas.flatMap(l => l.acoes.enviar ?? []);

  return (
    <div className={ui.pagina}>
      <Cabecalho icone={CreditCard} titulo="Pagamentos"
        descricao="Pagamentos baixados da Eskolare. Revise a identidade, ignore o que não deve ir e envie os escolhidos ao Conta Azul.">
        <SyncEskolare oQue="pagamentos" mutation={sync.mutation} progress={sync.progress} ultima={resumo?.ultima_sync ? fmtDataCurta(resumo.ultima_sync) : undefined}
          resumo={d => `${d.total} pagamentos processados, ${d.inseridos} gravados, ${d.erros} erros.`} />
      </Cabecalho>

      <BarraFiltros total={payments.data?.total} ativo={JSON.stringify(filtros) !== JSON.stringify(FILTROS_VAZIOS)} onLimpar={() => mudar(FILTROS_VAZIOS)}
        kpis={<FaixaKpis total={resumo?.total} ativos={filtros.status} onAlternar={alternarStatus} onTotal={() => mudar({ status: [] })}
          itens={kpis(PAYMENT_STATUS, resumo?.por_status, filtros.status)} />}>
        <CampoBusca valor={filtros.search} placeholder="código, tipo ou pedido" onChange={search => mudar({ search })} />
        <CampoFiltro label="Pedido" className="w-52" value={filtros.orderNumber} placeholder="968638755991-01" maxLength={100}
          onChange={e => mudar({ orderNumber: e.target.value })} />
        <Periodo label="Pago em" de={filtros.dateFrom} ate={filtros.dateTo} onChange={mudar} />
        <Chip ativo={filtros.ignorados} onClick={() => mudar({ ignorados: !filtros.ignorados })}>Mostrar ignorados</Chip>
      </BarraFiltros>

      {payments.isLoading && <EsqueletoTabela colunas={9} rotulo="Carregando pagamentos…" />}
      {payments.isError && <p className={ui.erro}>{mensagemErro(payments.error)}</p>}

      {payments.data && (
        <>
          <Tabela atualizando={payments.isPlaceholderData}>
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
                  <th className={ui.th}>Envio ao CA</th><th className={ui.th}>Baixa</th><th className={`${ui.th} text-right!`}>Ações</th>
                </tr>
              </thead>
              <tbody>
                {linhas.map(({ p, id, acoes }) => (
                  <tr key={id} onClick={() => setAberto(p)} className={`${ui.linha} cursor-pointer ${envio.marcados.has(id) ? ui.linhaMarcada : ''}`}>
                    <td className={ui.td} onClick={e => e.stopPropagation()} title={acoes.motivo ?? undefined}>
                      <input type="checkbox" aria-label={`Selecionar ${p.code ?? id}`} checked={envio.marcados.has(id)}
                        disabled={!acoes.enviar || envio.ocupado} onChange={e => acoes.enviar && envio.marcar([acoes.enviar], e.target.checked)} />
                    </td>
                    <td className={`${ui.td} ${ui.num}`}>{p.code ?? '—'}</td>
                    <td className={`${ui.td} min-w-28`}>{p.customer_name ?? '—'}</td>
                    <td className={ui.td}>{p.label || 'Pagamento'}</td>
                    <td className={`${ui.td} ${ui.num}`}>{p.order_number ?? '—'}</td>
                    <td className={ui.td}><StatusBadge status={p.status} label={paymentStatusLabel(p.status)} tom={paymentStatusTom(p.status)} /></td>
                    <td className={ui.td}>{p.payment_method?.name ?? '—'}</td>
                    <td className={`${ui.td} ${ui.num}`}>{fmtParcelas(p.installments, p.installment_amount)}</td>
                    <td className={`${ui.td} ${ui.num} text-right`}>{fmtBRL(p.amount)}</td>
                    <td className={`${ui.td} ${ui.num}`} title={fmtData(p.date_paid)}>{fmtDataCurta(p.date_paid)}</td>
                    <td className={ui.td}><EnvioBadge status={p.status_envio} title={p.mensagem_erro ?? undefined} /></td>
                    <td className={ui.td}><BaixaBadge b={p.baixas} /></td>
                    <td className={ui.td}>
                      <AcoesLinha onDetalhes={() => setAberto(p)} onEditar={() => setEditando(id)} envio={{
                        acoes, ocupado: envio.ocupado,
                        onEnviar: () => acoes.enviar && envio.enviar([acoes.enviar]),
                        onIgnorar: () => envio.ignorar({ id, uids: acoes.ignorar }, p.code ?? ''),
                        onRestaurar: () => envio.restaurar({ id, uids: acoes.restaurar }),
                      }} />
                    </td>
                  </tr>
                ))}
                {linhas.length === 0 && (
                  <tr><td className={ui.td} colSpan={13}>
                    {resumo?.total ? 'Nenhum pagamento com esses filtros. Use “Limpar filtros” para ver todos.' : 'Ainda não há pagamentos. Clique em “Sincronizar Eskolare” para trazê-los.'}
                  </td></tr>
                )}
              </tbody>
          </Tabela>
          <Paginacao offset={offset} total={total} tamanho={PAGE_SIZE} onChange={setOffset} />
        </>
      )}

      <BulkActionBar envio={envio} />
      {aberto && <PaymentDetails payment={aberto} onClose={() => setAberto(null)} />}
      {editando && <IdentidadeModal alvo={{ origem: 'payments', uid: editando }} onClose={() => setEditando(null)} />}
    </div>
  );
}
