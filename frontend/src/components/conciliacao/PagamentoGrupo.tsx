import { useCallback } from 'react';
import { ChevronDown, PanelRight, Upload } from 'lucide-react';
import { ParcelaLinha } from './ParcelaLinha';
import { ReconBadge } from './ReconBadge';
import { chaveParcela } from '../../hooks/useConciliacao';
import { COLUNAS } from '../../lib/conciliacao';
import { ui } from '../../lib/estilos';
import { fmtBRL, fmtDataCurta } from '../../lib/orderStatus';
import type { PagamentoConciliacao, ParcelaConciliacao } from '../../types';

interface Props {
  pg: PagamentoConciliacao;
  recolhido: boolean;
  onRecolher: (uid: string) => void;
  onAbrirPainel: (code: string) => void;
  estaAberta: (chave: string) => boolean;
  onAlternarParcela: (chave: string) => void;
  ocupadas: ReadonlySet<string>;
  onAcao: (p: ParcelaConciliacao, pg: PagamentoConciliacao) => void;
  onEnviarPedido: (pg: PagamentoConciliacao) => void;
  enviando: boolean;
}

/** Um pagamento: cabeçalho (contexto, 1×) + uma linha por parcela. */
export function PagamentoGrupo({ pg, recolhido, onRecolher, onAbrirPainel, estaAberta, onAlternarParcela,
  ocupadas, onAcao, onEnviarPedido, enviando }: Props) {
  const parcelas = pg.installments ?? pg.parcelas.length;
  const acaoDaLinha = useCallback((p: ParcelaConciliacao) => onAcao(p, pg), [onAcao, pg]);
  return (
    <tbody>
      <tr className="bg-slate-50">
        <td colSpan={COLUNAS} className={`${ui.td} border-slate-200! py-2`}>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
            <button type="button" aria-expanded={!recolhido} aria-label={`${recolhido ? 'Mostrar' : 'Recolher'} parcelas de ${pg.code}`}
              onClick={() => onRecolher(pg.payment_uid)}
              className="flex cursor-pointer items-center rounded border-0 bg-transparent p-0.5 text-slate-500 hover:bg-slate-200">
              <ChevronDown size={16} aria-hidden className={`transition-transform duration-150 ${recolhido ? '-rotate-90' : ''}`} />
            </button>
            {pg.code && (
              <button type="button" onClick={() => onAbrirPainel(pg.code!)} title="Ver cliente, datas e divergência"
                className={`${ui.link} ${ui.num} cursor-pointer border-0 bg-transparent p-0 font-mono text-[13px]`}>
                {pg.code}
              </button>
            )}
            {pg.customer_name && <span className="text-[13px] font-medium text-slate-800">{pg.customer_name}</span>}
            {pg.itens.length > 0 && (
              <span className="max-w-80 truncate text-[13px] text-slate-600" title={pg.itens.join('\n')}>
                {pg.itens[0]}{pg.itens.length > 1 && <span className="text-slate-400"> (+{pg.itens.length - 1} {pg.itens.length === 2 ? 'item' : 'itens'})</span>}
              </span>
            )}
            <span className="text-[13px] text-slate-500">
              Pedido <span className={`${ui.num} text-slate-700`}>{pg.order_number ?? '—'}</span>
              {pg.order_date && <> de <span className={ui.num}>{new Date(pg.order_date).toLocaleDateString('pt-BR')}</span></>}
            </span>
            <span className={`${ui.num} text-[13px] font-semibold`}>{fmtBRL(pg.amount)}</span>
            <span className={`${ui.num} text-[13px] text-slate-500`}>{parcelas} {parcelas === 1 ? 'parcela' : 'parcelas'}</span>
            {pg.date_paid && <span className={`${ui.num} text-[13px] text-slate-500`}>pago {fmtDataCurta(pg.date_paid)}</span>}
            {pg.code && (
              <button type="button" onClick={() => onAbrirPainel(pg.code!)} aria-label={`Detalhes de ${pg.code}`} title="Detalhes: cliente, itens, pagamento e Conta Azul"
                className="flex cursor-pointer items-center gap-1 rounded-md border-0 bg-transparent px-1.5 py-0.5 font-sans text-xs text-slate-500 hover:bg-slate-200 hover:text-slate-700">
                <PanelRight size={14} aria-hidden />Detalhes
              </button>
            )}
            <span className="ml-auto flex items-center gap-3">
              {pg.pode_enviar && (
                <button type="button" disabled={enviando} onClick={() => onEnviarPedido(pg)}
                  title="Cria 1 entrada no Conta Azul com todas as parcelas deste pagamento"
                  className="inline-flex cursor-pointer items-center gap-1 rounded-md border-0 bg-emerald-600 px-2.5 py-1 font-sans text-xs font-medium text-white
                    transition-colors duration-150 enabled:hover:bg-emerald-700 focus-visible:ring-2 focus-visible:ring-blue-400 focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-50">
                  <Upload size={12} aria-hidden />Enviar pedido
                </button>
              )}
              <ReconBadge status={pg.recon_status} />
            </span>
          </div>
        </td>
      </tr>
      {!recolhido && pg.parcelas.map(p => {
        const chave = chaveParcela(p.batch_uid, p.installment);
        return <ParcelaLinha key={chave} p={p} parcelas={parcelas} aberta={estaAberta(chave)} onAlternar={onAlternarParcela}
          ocupada={ocupadas.has(chave)} onAcao={acaoDaLinha} />;
      })}
      {!recolhido && pg.parcelas.length === 0 && (
        <tr><td colSpan={COLUNAS} className={`${ui.td} pl-14! text-[13px] text-slate-500`}>A Eskolare ainda não gerou as parcelas deste pagamento.</td></tr>
      )}
    </tbody>
  );
}
