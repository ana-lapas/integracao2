import { useCallback, useMemo } from 'react';
import { ChevronDown, PanelRight, Upload } from 'lucide-react';
import { GrupoParcelasLinha } from './GrupoParcelas';
import { ReconBadge } from './ReconBadge';
import { chaveParcela } from '../../hooks/useConciliacao';
import { agruparParcelas, COLUNAS, resumoProgresso, type GrupoParcelas } from '../../lib/conciliacao';
import { ui } from '../../lib/estilos';
import { fmtBRL } from '../../lib/orderStatus';
import { TONS } from '../../lib/tons';
import type { PagamentoConciliacao } from '../../types';

interface Props {
  pg: PagamentoConciliacao;
  recolhido: boolean;
  onRecolher: (uid: string) => void;
  onAbrirPainel: (code: string) => void;
  estaAberto: (chave: string) => boolean;
  onAlternarLinha: (chave: string) => void;
  ocupadas: ReadonlySet<string>;
  onAcao: (g: GrupoParcelas, pg: PagamentoConciliacao) => void;
  onEnviarPedido: (pg: PagamentoConciliacao) => void;
  enviando: boolean;
}

const dia = (iso: string | null) => (iso ? new Date(iso).toLocaleDateString('pt-BR') : null);

/**
 * Um pagamento: cabeçalho em 3 linhas (quem · quanto e quando · progresso) + 1 linha por grupo de
 * parcelas iguais. O produto fica no tooltip do código e no painel Detalhes, não no cabeçalho.
 */
export function PagamentoGrupo({ pg, recolhido, onRecolher, onAbrirPainel, estaAberto, onAlternarLinha,
  ocupadas, onAcao, onEnviarPedido, enviando }: Props) {
  const total = pg.installments ?? pg.parcelas.length;
  const grupos = useMemo(() => agruparParcelas(pg.parcelas, total), [pg.parcelas, total]);
  const progresso = resumoProgresso(pg.progresso);
  const acaoDoGrupo = useCallback((g: GrupoParcelas) => onAcao(g, pg), [onAcao, pg]);
  const pago = dia(pg.date_paid), pedido = dia(pg.order_date);
  const itens = pg.itens.length ? `Itens:\n${pg.itens.join('\n')}` : undefined;

  return (
    <tbody>
      <tr className="bg-slate-50">
        <td colSpan={COLUNAS} className={`${ui.td} border-slate-200! py-2`}>
          <div className="flex items-start gap-2">
            <button type="button" aria-expanded={!recolhido} aria-label={`${recolhido ? 'Mostrar' : 'Recolher'} parcelas de ${pg.code}`}
              onClick={() => onRecolher(pg.payment_uid)}
              className="mt-0.5 flex cursor-pointer items-center rounded border-0 bg-transparent p-0.5 text-slate-500 hover:bg-slate-200">
              <ChevronDown size={16} aria-hidden className={`transition-transform duration-150 ${recolhido ? '-rotate-90' : ''}`} />
            </button>
            <div className="flex min-w-0 flex-1 flex-col gap-0.5">
              {/* 1: quem */}
              <div className="flex flex-wrap items-center gap-x-3">
                {pg.code && (
                  <button type="button" onClick={() => onAbrirPainel(pg.code!)} title={itens ?? 'Ver cliente, itens, pagamento e Conta Azul'}
                    className={`${ui.link} ${ui.num} cursor-pointer border-0 bg-transparent p-0 font-mono text-[13px]`}>
                    {pg.code}
                  </button>
                )}
                {pg.customer_name && <span className="text-[13px] font-medium text-slate-800">{pg.customer_name}</span>}
                {pg.code && (
                  <button type="button" onClick={() => onAbrirPainel(pg.code!)} aria-label={`Detalhes de ${pg.code}`} title={itens ?? 'Detalhes'}
                    className="flex cursor-pointer items-center gap-1 rounded-md border-0 bg-transparent px-1.5 py-0.5 font-sans text-xs text-slate-500 hover:bg-slate-200 hover:text-slate-700">
                    <PanelRight size={14} aria-hidden />Detalhes
                  </button>
                )}
                <span className="ml-auto flex items-center gap-3">
                  {/* Com parcelas, o botão fica na linha do grupo (1 por linha); aqui só para o pagamento ainda sem parcelas */}
                  {pg.pode_enviar && pg.parcelas.length === 0 && (
                    <button type="button" disabled={enviando} onClick={() => onEnviarPedido(pg)}
                      title="Cria 1 entrada em aberto no Conta Azul com todas as parcelas deste pagamento"
                      className="inline-flex cursor-pointer items-center gap-1 rounded-md border-0 bg-emerald-600 px-2.5 py-1 font-sans text-xs font-medium text-white
                        transition-colors duration-150 enabled:hover:bg-emerald-700 focus-visible:ring-2 focus-visible:ring-blue-400 focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-50">
                      <Upload size={12} aria-hidden />Criar entrada no CA
                    </button>
                  )}
                  {/* Selo só quando algo não bate: o caso feliz não repete "Conciliado" */}
                  {pg.recon_status !== 'OK' && <ReconBadge status={pg.recon_status} />}
                </span>
              </div>
              {/* 2: quanto e quando */}
              <div className={`${ui.num} text-[13px] text-slate-600`}>
                <span className="font-semibold text-slate-800">{fmtBRL(pg.amount)}</span>
                {total > 1 && pg.installment_amount != null && <> · {total}× {fmtBRL(pg.installment_amount)}</>}
                {total === 1 && <> · à vista</>}
                {pago && <> · pago em {pago}</>}
                {pg.order_number && <> · pedido {pg.order_number}{pedido && ` de ${pedido}`}</>}
              </div>
              {/* 3: progresso, uma contagem por estado (os mesmos da coluna Situação) */}
              {progresso.length > 0 && (
                <div className="flex flex-wrap items-center gap-x-3 text-xs text-slate-600" aria-label="Progresso das parcelas">
                  {progresso.map(r => (
                    <span key={r.estado} className="inline-flex items-center gap-1.5">
                      <span aria-hidden className={`size-1.5 rounded-full ${TONS[r.tom].ponto}`} />{r.texto}
                    </span>
                  ))}
                </div>
              )}
            </div>
          </div>
        </td>
      </tr>
      {!recolhido && grupos.map(g => (
        <GrupoParcelasLinha key={g.chave} g={g} total={total} aberto={estaAberto(g.chave)} onAlternar={onAlternarLinha}
          ocupado={g.parcelas.some(p => ocupadas.has(chaveParcela(p.batch_uid, p.installment)))} onAcao={acaoDoGrupo} />
      ))}
      {!recolhido && pg.parcelas.length === 0 && (
        <tr><td colSpan={COLUNAS} className={`${ui.td} pl-14! text-[13px] text-slate-500`}>A Eskolare ainda não gerou as parcelas deste pagamento.</td></tr>
      )}
    </tbody>
  );
}
