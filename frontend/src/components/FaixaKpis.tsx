import type { ReactNode } from 'react';
import { TONS } from '../lib/tons';
import type { Tom } from '../lib/tons';

export interface Kpi<T extends string> { valor: T; label: string; n: number; tom: Tom; dica?: string; }

interface Props<T extends string> {
  total: number | undefined;        // undefined = ainda carregando
  rotuloTotal?: string;
  itens: Kpi<T>[];
  ativos: readonly T[];
  onAlternar: (valor: T) => void;   // clicar de novo remove
  onTotal: () => void;              // limpa o filtro desta faixa
  children?: ReactNode;             // ação extra à direita
}

const base = 'flex min-w-24 cursor-pointer flex-col rounded-lg border-0 px-3 py-1.5 text-left font-sans transition-colors duration-150 '
  + 'focus-visible:ring-2 focus-visible:ring-blue-400 focus-visible:outline-none';

/** Números do topo que são os próprios filtros: contagem e seleção num lugar só. */
export function FaixaKpis<T extends string>({ total, rotuloTotal = 'Total', itens, ativos, onAlternar, onTotal, children }: Props<T>) {
  return (
    <div role="group" aria-label="Filtrar por situação" className="flex flex-wrap items-stretch gap-1">
      <button type="button" aria-pressed={!ativos.length} onClick={onTotal}
        className={`${base} ${ativos.length ? 'bg-transparent hover:bg-slate-100' : 'bg-slate-100'}`}>
        <span className="text-xs text-slate-500">{rotuloTotal}</span>{' '}
        <strong className="text-base leading-5 font-semibold text-slate-800 tabular-nums">{total ?? '–'}</strong>
      </button>
      {itens.map(({ valor, label, n, tom, dica }) => {
        const ativo = ativos.includes(valor), t = TONS[tom];
        return (
          <button key={valor} type="button" title={dica} aria-pressed={ativo} onClick={() => onAlternar(valor)}
            className={`${base} ${ativo ? `${t.fundo} ring-1 ring-current/25 ${t.texto}` : 'bg-transparent text-slate-800 hover:bg-slate-100'}`}>
            <span className={`flex items-center gap-1.5 text-xs whitespace-nowrap ${ativo ? '' : 'text-slate-500'}`}>
              <span aria-hidden className={`size-1.5 rounded-full ${t.ponto}`} />{label}
            </span>{' '}
            <strong className="text-base leading-5 font-semibold tabular-nums">{n}</strong>
          </button>
        );
      })}
      {children && <div className="ml-auto flex items-center">{children}</div>}
    </div>
  );
}
