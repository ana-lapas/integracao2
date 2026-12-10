import { useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { api } from '../lib/api';
import { BulkActionBar } from '../components/BulkActionBar';
import { EditPaymentModal } from '../components/EditPaymentModal';
import { StatusBadge } from '../components/OrderDetails';
import { PaymentDetails } from '../components/PaymentDetails';
import { SyncButton } from '../components/SyncButton';
import { Botao, CardResumo, Chip, EnvioBadge, Paginacao } from '../components/ui';
import { useContaAzulStatus } from '../hooks/useContaAzulStatus';
import { useAlterarPayment, useEnviarPayments } from '../hooks/usePaymentActions';
import { useSyncStreamMutation } from '../hooks/useSyncStreamMutation';
import { mensagemErro } from '../lib/apiError';
import { podeEnviar, podeIgnorar } from '../lib/envioStatus';
import { ui } from '../lib/estilos';
import { fmtBRL, fmtData } from '../lib/orderStatus';
import {
  PAYMENT_STATUS, PAYMENT_STATUS_CARDS, fmtParcelas, paymentStatusCor, paymentStatusLabel,
} from '../lib/paymentStatus';
import type { EskolarePayment, PaymentsPage as PaymentsResponse } from '../types';

const PAGE_SIZE = 50;
const MAX_ENVIO = 500;   // limite do endpoint /sync/bulk
export const SYNC_PAYMENTS_ENDPOINT = '/api/v1/eskolare/sync/payments/stream';
const INVALIDATE = ['payments'];

interface Filtros { status: string[]; orderNumber: string; search: string; dateFrom: string; dateTo: string; ignorados: boolean; }
const FILTROS_VAZIOS: Filtros = { status: [], orderNumber: '', search: '', dateFrom: '', dateTo: '', ignorados: false };

/** Aba de pagamentos: sync (SSE), filtros, tabela com ações por linha e envio em massa ao Conta Azul. */
export function PaymentsPage() {
  const [offset, setOffset] = useState(0);
  const [filtros, setFiltros] = useState<Filtros>(FILTROS_VAZIOS);
  const [aberto, setAberto] = useState<EskolarePayment | null>(null);
  const [editando, setEditando] = useState<EskolarePayment | null>(null);
  const [marcados, setMarcados] = useState<ReadonlySet<string>>(new Set());   // mantidos ao trocar de página
  const sync = useSyncStreamMutation(SYNC_PAYMENTS_ENDPOINT, INVALIDATE);
  const contaAzul = useContaAzulStatus();
  const envio = useEnviarPayments();
  const alterar = useAlterarPayment();
  const dryRun = contaAzul.data?.dry_run ?? false;
  const ocupado = envio.mutation.isPending || alterar.isPending;

  // Mudar filtro volta à 1ª página e limpa a seleção (não enviar o que saiu da vista)
  const mudar = (patch: Partial<Filtros>) => { setFiltros(f => ({ ...f, ...patch })); setOffset(0); setMarcados(new Set()); };
  const alternarStatus = (s: string) =>
    mudar({ status: filtros.status.includes(s) ? filtros.status.filter(x => x !== s) : [...filtros.status, s] });

  const marcar = (uids: string[], ligar: boolean) => setMarcados(m => {
    const novo = new Set(m);
    uids.forEach(u => (ligar ? novo.add(u) : novo.delete(u)));
    return novo;
  });

  const enviar = (uids: string[]) => {
    if (uids.length > MAX_ENVIO) { window.alert(`Selecione no máximo ${MAX_ENVIO} pagamentos por envio.`); return; }
    const alvo = uids.length === 1 ? '1 pagamento' : `${uids.length} pagamentos`;
    if (!window.confirm(dryRun ? `Simular o envio de ${alvo}? Nada será gravado no Conta Azul.` : `Enviar ${alvo} para o Conta Azul?`)) return;
    envio.mutation.mutate({ payment_uids: uids }, { onSuccess: () => marcar(uids, false) });
  };

  const ignorar = (p: EskolarePayment) => {
    if (!window.confirm(`Ignorar o pagamento ${p.code ?? ''}? Ele não será enviado ao Conta Azul. Dá para restaurar depois.`)) return;
    alterar.mutate({ uid: p.eskolare_uid, acao: 'ignorar' }, { onSuccess: () => marcar([p.eskolare_uid], false) });
  };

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
  const enviaveis = (payments.data?.items ?? []).filter(podeEnviar).map(p => p.eskolare_uid);
  const paginaMarcada = enviaveis.length > 0 && enviaveis.every(u => marcados.has(u));

  return (
    <div className={ui.pagina}>
      <h1 className={ui.titulo}>💳 Pagamentos</h1>

      <div className="mb-4">
        <SyncButton
          mutation={sync.mutation}
          progress={sync.progress}
          label="🔄 Sincronizar Pagamentos"
          successLabel={(d) => `${d.total} pagamentos processados, ${d.inseridos} gravados, ${d.erros} erros (${d.duracao_s}s)`}
        />
        <div className="mt-1.5 text-[13px] text-slate-500">Última sync: {fmtData(resumo?.ultima_sync ?? null)}</div>
      </div>

      {/* Cards: visão geral (não depende dos filtros) */}
      <div className="mb-5 flex flex-wrap gap-3">
        <CardResumo titulo="Total" valor={resumo?.total ?? '—'} />
        {PAYMENT_STATUS_CARDS.map(({ status, titulo }) => (
          <CardResumo key={status} titulo={titulo} valor={resumo?.por_status[status] ?? 0} cor={paymentStatusCor(status)} />
        ))}
      </div>

      {/* Filtros */}
      <div className={`${ui.card} mb-4`}>
        <div className="mb-3 flex flex-wrap gap-2" role="group" aria-label="Filtrar por status">
          {Object.keys(PAYMENT_STATUS).map(s => (
            <Chip key={s} ativo={filtros.status.includes(s)} onClick={() => alternarStatus(s)}>{paymentStatusLabel(s)}</Chip>
          ))}
          <span className="border-0 border-l border-slate-200" />
          <Chip ativo={filtros.ignorados} onClick={() => mudar({ ignorados: !filtros.ignorados })}>🗑️ Mostrar ignorados</Chip>
        </div>
        <div className="flex flex-wrap items-center gap-3 text-[13px] text-slate-600">
          <label>Pedido: <input value={filtros.orderNumber} placeholder="968638755991-01" maxLength={100}
            onChange={e => mudar({ orderNumber: e.target.value })} className={`${ui.input} w-40`} /></label>
          <label>Busca: <input value={filtros.search} placeholder="código, tipo ou pedido" maxLength={100}
            onChange={e => mudar({ search: e.target.value })} className={`${ui.input} w-52`} /></label>
          <label>Pago de: <input type="date" value={filtros.dateFrom} onChange={e => mudar({ dateFrom: e.target.value })} className={ui.input} /></label>
          <label>até: <input type="date" value={filtros.dateTo} onChange={e => mudar({ dateTo: e.target.value })} className={ui.input} /></label>
          <Botao onClick={() => mudar(FILTROS_VAZIOS)}>Limpar</Botao>
          <span>{total} encontrados</span>
        </div>
      </div>

      {payments.isLoading && <p>Carregando…</p>}
      {payments.isError && <p className={ui.erro}>❌ {mensagemErro(payments.error)}</p>}
      {alterar.isError && <p role="alert" className={ui.erro}>❌ {mensagemErro(alterar.error)}</p>}

      {payments.data && (
        <>
          <div className={ui.tabelaBox}>
            <table className={ui.tabela}>
              <thead>
                <tr>
                  <th className={ui.th}>
                    <input type="checkbox" aria-label="Selecionar todos desta página" checked={paginaMarcada}
                      disabled={!enviaveis.length || ocupado} onChange={e => marcar(enviaveis, e.target.checked)} />
                  </th>
                  <th className={ui.th}>Código</th><th className={ui.th}>Cliente</th><th className={ui.th}>Tipo</th>
                  <th className={ui.th}>Pedido</th><th className={ui.th}>Status</th><th className={ui.th}>Forma</th>
                  <th className={ui.th}>Parcelas</th><th className={`${ui.th} text-right!`}>Total</th><th className={ui.th}>Pago em</th>
                  <th className={ui.th}>Envio CA</th><th className={ui.th}>Ações</th>
                </tr>
              </thead>
              <tbody>
                {payments.data.items.map(p => {
                  const uid = p.eskolare_uid;
                  return (
                    <tr key={uid} onClick={() => setAberto(p)} title="Ver detalhes"
                        className={`${ui.linha} cursor-pointer ${marcados.has(uid) ? 'bg-blue-50' : ''}`}>
                      <td className={ui.td} onClick={e => e.stopPropagation()}>
                        <input type="checkbox" aria-label={`Selecionar ${p.code ?? uid}`} checked={marcados.has(uid)}
                          disabled={!podeEnviar(p) || ocupado} onChange={e => marcar([uid], e.target.checked)} />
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
                      <td className={ui.td} onClick={e => e.stopPropagation()}>
                        {/* Visíveis no hover, com foco do teclado e em telas de toque */}
                        <div className="flex gap-0.5 opacity-0 group-focus-within:opacity-100 group-hover:opacity-100 pointer-coarse:opacity-100">
                          <Botao tom="icone" title="Editar contato" aria-label="Editar contato" disabled={!p.order_uid}
                            onClick={() => setEditando(p)}>✏️</Botao>
                          <Botao tom="icone" title="Enviar para o CA" aria-label="Enviar para o CA"
                            disabled={!podeEnviar(p) || ocupado || !contaAzul.data} onClick={() => enviar([uid])}>🚀</Botao>
                          {p.status_envio === 'IGNORADO' ? (
                            <Botao tom="icone" title="Restaurar" aria-label="Restaurar" disabled={ocupado}
                              onClick={() => alterar.mutate({ uid, acao: 'restaurar' })}>↩️</Botao>
                          ) : (
                            <Botao tom="icone" title="Ignorar" aria-label="Ignorar" disabled={!podeIgnorar(p) || ocupado}
                              onClick={() => ignorar(p)}>🗑️</Botao>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
                {payments.data.items.length === 0 && (
                  <tr><td className={ui.td} colSpan={12}>
                    {resumo?.total ? 'Nenhum pagamento com esses filtros.' : 'Nenhum pagamento sincronizado. Clique em “Sincronizar Pagamentos”.'}
                  </td></tr>
                )}
              </tbody>
            </table>
          </div>
          <Paginacao offset={offset} total={total} tamanho={PAGE_SIZE} onChange={setOffset} />
        </>
      )}

      <BulkActionBar
        selecionados={marcados.size} dryRun={dryRun} pronto={!!contaAzul.data}
        envio={envio.mutation} progress={envio.progress}
        onEnviar={() => enviar([...marcados])}
        onLimpar={() => { setMarcados(new Set()); envio.mutation.reset(); }}
      />
      {aberto && <PaymentDetails payment={aberto} onClose={() => setAberto(null)} />}
      {editando && <EditPaymentModal payment={editando} onClose={() => setEditando(null)} />}
    </div>
  );
}
