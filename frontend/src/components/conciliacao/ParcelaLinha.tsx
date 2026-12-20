import { memo } from 'react';
import { ChevronRight, Landmark } from 'lucide-react';
import { Badge, EnvioBadge } from '../ui';
import { ReconBadge } from './ReconBadge';
import { chaveParcela, useTransacoesParcela } from '../../hooks/useConciliacao';
import { BATCH_STATUS, COLUNAS, EVENTOS, TX_STATUS } from '../../lib/conciliacao';
import { mensagemErro } from '../../lib/apiError';
import { ui } from '../../lib/estilos';
import { fmtBRL, fmtDataCurta } from '../../lib/orderStatus';
import type { Money, ParcelaConciliacao } from '../../types';

const soma = (...v: Money[]) => v.reduce<number>((t, x) => t + (Number(x) || 0), 0);

/** Baixa no Conta Azul: o id quando feita; erro/verificar com o motivo; senão, "—". */
function Baixa({ p }: { p: ParcelaConciliacao }) {
  if (p.conta_azul_baixa_id) return <Badge tom="verde" icone={Landmark} title={`Baixa ${p.conta_azul_baixa_id}`}>Baixada</Badge>;
  if (p.status_envio === 'ERRO' || p.status_envio === 'VERIFICAR_MANUAL') return <EnvioBadge status={p.status_envio} title={p.mensagem_erro ?? undefined} />;
  return <span className="text-slate-400" title={p.mensagem_erro ?? undefined}>—</span>;
}

interface Props { p: ParcelaConciliacao; parcelas: number; aberta: boolean; onAlternar: (chave: string) => void; }

/**
 * Linha = parcela (a unidade de ação). Nunca mostra o total do pagamento, dados do cliente nem o
 * status de cada transação: isso fica no cabeçalho, no painel e na expansão.
 */
export const ParcelaLinha = memo(function ParcelaLinha({ p, parcelas, aberta, onAlternar }: Props) {
  const chave = chaveParcela(p.batch_uid, p.installment);
  const situacao = BATCH_STATUS[p.batch_status] ?? { label: p.batch_status, tom: 'cinza' as const };
  return (
    <>
      <tr className={`${ui.linha} cursor-pointer`} onClick={() => onAlternar(chave)}>
        <td className={`${ui.td} w-8 pl-6!`}>
          <button type="button" aria-expanded={aberta} aria-label={`${aberta ? 'Fechar' : 'Ver'} transações da parcela ${p.installment}`}
            onClick={e => { e.stopPropagation(); onAlternar(chave); }}
            className="flex cursor-pointer items-center rounded border-0 bg-transparent p-0.5 text-slate-500 hover:bg-slate-200">
            <ChevronRight size={16} aria-hidden className={`transition-transform duration-150 ${aberta ? 'rotate-90' : ''}`} />
          </button>
        </td>
        <td className={`${ui.td} ${ui.num}`}>{p.installment}/{parcelas}</td>
        <td className={`${ui.td} ${ui.num} font-mono text-xs`}>{p.batch_number ?? '—'}</td>
        <td className={`${ui.td} ${ui.num} text-right`}>{fmtBRL(p.gross_amount)}</td>
        <td className={`${ui.td} ${ui.num} text-right`} title={`Comissão ${fmtBRL(p.commission_amount)} + antecipação ${fmtBRL(p.anticipation_amount)}`}>
          {fmtBRL(soma(p.commission_amount, p.anticipation_amount))}
        </td>
        <td className={`${ui.td} ${ui.num} text-right font-medium`}>{fmtBRL(p.net_amount)}</td>
        <td className={ui.td}><Badge tom={situacao.tom}>{situacao.label}</Badge></td>
        <td className={ui.td}><Baixa p={p} /></td>
        <td className={ui.td}><ReconBadge status={p.recon_status} /></td>
      </tr>
      {aberta && <ParcelaExpansao p={p} />}
    </>
  );
});

/** Transações da parcela, buscadas só agora (lazy). Taxas aparecem como débito. */
function ParcelaExpansao({ p }: { p: ParcelaConciliacao }) {
  const txs = useTransacoesParcela(p.batch_uid, p.installment, true);
  return (
    <tr>
      <td colSpan={COLUNAS} className="border-0 bg-slate-50/70 px-3 py-2 pl-14">
        {txs.isLoading && <span className="text-xs text-slate-500">Buscando transações…</span>}
        {txs.isError && (
          <span className="text-xs text-red-700">
            {mensagemErro(txs.error)} <button type="button" className={`${ui.link} cursor-pointer border-0 bg-transparent p-0 text-xs`} onClick={() => txs.refetch()}>Tentar de novo</button>
          </span>
        )}
        {txs.data && (
          <table className="w-full max-w-3xl border-collapse text-xs" aria-label={`Transações da parcela ${p.installment}`}>
            <thead>
              <tr className="text-left text-slate-500">
                <th className="py-1 pr-3 font-medium">Evento</th><th className="py-1 pr-3 font-medium">Situação</th>
                <th className="py-1 pr-3 font-medium">Liquidação</th><th className="py-1 pr-3 font-medium">Saque</th>
                <th className="py-1 text-right font-medium">Valor</th>
              </tr>
            </thead>
            <tbody>
              {txs.data.map(t => {
                const debito = t.type === 'debit';
                return (
                  <tr key={t.eskolare_uid} className={t.event === 'chargeback' ? 'text-red-700' : ''}>
                    <td className="py-1 pr-3">{EVENTOS[t.event] ?? t.event}</td>
                    <td className="py-1 pr-3">{TX_STATUS[t.status] ?? t.status}</td>
                    <td className={`py-1 pr-3 ${ui.num}`}>{fmtDataCurta(t.date)}</td>
                    <td className={`py-1 pr-3 ${ui.num}`}>{t.withdrawal_code ? `${t.withdrawal_code} · ${fmtDataCurta(t.withdrawal_date)}` : '—'}</td>
                    <td className={`py-1 text-right ${ui.num}`}>{debito ? '−' : ''}{fmtBRL(t.amount)}</td>
                  </tr>
                );
              })}
              {txs.data.length === 0 && <tr><td colSpan={5} className="py-1 text-slate-500">Nenhuma transação.</td></tr>}
            </tbody>
          </table>
        )}
      </td>
    </tr>
  );
}
