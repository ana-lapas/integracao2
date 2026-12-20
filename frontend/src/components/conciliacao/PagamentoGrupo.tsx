import { ChevronDown } from 'lucide-react';
import { ParcelaLinha } from './ParcelaLinha';
import { ReconBadge } from './ReconBadge';
import { chaveParcela } from '../../hooks/useConciliacao';
import { COLUNAS } from '../../lib/conciliacao';
import { ui } from '../../lib/estilos';
import { fmtBRL, fmtDataCurta } from '../../lib/orderStatus';
import type { PagamentoConciliacao } from '../../types';

interface Props {
  pg: PagamentoConciliacao;
  recolhido: boolean;
  onRecolher: (uid: string) => void;
  onAbrirPainel: (code: string) => void;
  estaAberta: (chave: string) => boolean;
  onAlternarParcela: (chave: string) => void;
}

/** Um pagamento: cabeçalho (contexto, 1×) + uma linha por parcela. */
export function PagamentoGrupo({ pg, recolhido, onRecolher, onAbrirPainel, estaAberta, onAlternarParcela }: Props) {
  const parcelas = pg.installments ?? pg.parcelas.length;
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
            <span className="text-[13px] text-slate-500">Pedido <span className={`${ui.num} text-slate-700`}>{pg.order_number ?? '—'}</span></span>
            <span className={`${ui.num} text-[13px] font-semibold`}>{fmtBRL(pg.amount)}</span>
            <span className={`${ui.num} text-[13px] text-slate-500`}>{parcelas} {parcelas === 1 ? 'parcela' : 'parcelas'}</span>
            {pg.date_paid && <span className={`${ui.num} text-[13px] text-slate-500`}>pago {fmtDataCurta(pg.date_paid)}</span>}
            <span className="ml-auto"><ReconBadge status={pg.recon_status} /></span>
          </div>
        </td>
      </tr>
      {!recolhido && pg.parcelas.map(p => {
        const chave = chaveParcela(p.batch_uid, p.installment);
        return <ParcelaLinha key={chave} p={p} parcelas={parcelas} aberta={estaAberta(chave)} onAlternar={onAlternarParcela} />;
      })}
      {!recolhido && pg.parcelas.length === 0 && (
        <tr><td colSpan={COLUNAS} className={`${ui.td} pl-14! text-[13px] text-slate-500`}>A Eskolare ainda não gerou as parcelas deste pagamento.</td></tr>
      )}
    </tbody>
  );
}
