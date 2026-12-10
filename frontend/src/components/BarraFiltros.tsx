import type { InputHTMLAttributes, ReactNode } from 'react';
import { Search, X } from 'lucide-react';
import { Botao } from './ui';
import { ui } from '../lib/estilos';

interface Props {
  kpis: ReactNode;           // FaixaKpis
  children?: ReactNode;      // campos e chips, numa linha só
  total: number | undefined; // undefined = ainda carregando (não mostrar "0 resultados")
  ativo: boolean;            // há filtro aplicado → mostra "Limpar filtros"
  onLimpar: () => void;
}

/** Bloco único das listas: números clicáveis em cima, campos embaixo. Compacto para a tabela subir na tela. */
export function BarraFiltros({ kpis, children, total, ativo, onLimpar }: Props) {
  return (
    <section aria-label="Filtros" className="mb-3 rounded-xl bg-white p-2 shadow-sm">
      {kpis}
      <div className="mt-2 flex flex-wrap items-center gap-2">
        {children}
        <span className="ml-auto flex items-center gap-1 pr-2 text-[13px] text-slate-500 tabular-nums" aria-live="polite">
          {ativo && <Botao tom="discreto" icone={X} className="h-8! px-2.5! text-xs!" onClick={onLimpar}>Limpar filtros</Botao>}
          {total !== undefined && `${total} ${total === 1 ? 'resultado' : 'resultados'}`}
        </span>
      </div>
    </section>
  );
}

/** Campo com o rótulo dentro, à esquerda do valor. */
export function CampoFiltro({ label, className = '', ...props }: InputHTMLAttributes<HTMLInputElement> & { label: string }) {
  return (
    <label className={`flex h-9 items-center rounded-lg bg-slate-100 pl-3 text-[13px] whitespace-nowrap text-slate-500 transition-[background-color,box-shadow]
      focus-within:bg-white focus-within:ring-2 focus-within:ring-blue-300 hover:bg-slate-200/70 ${className}`}>
      {label}<input {...props} className={`${ui.input} min-w-0 flex-1 bg-transparent! px-2! tabular-nums focus:ring-0`} />
    </label>
  );
}

export function CampoBusca({ valor, onChange, placeholder }: { valor: string; onChange: (v: string) => void; placeholder: string }) {
  return (
    <span className="relative min-w-56 flex-1">
      <Search size={15} aria-hidden className="pointer-events-none absolute top-2.5 left-3 text-slate-500" />
      <input type="search" aria-label={`Buscar: ${placeholder}`} value={valor} maxLength={100} placeholder={`Buscar por ${placeholder}`}
        onChange={e => onChange(e.target.value)} className={`${ui.input} w-full pl-9!`} />
    </span>
  );
}

interface PeriodoProps { label: string; de: string; ate: string; onChange: (p: { dateFrom?: string; dateTo?: string }) => void; }

/** De/até num bloco só. */
export function Periodo({ label, de, ate, onChange }: PeriodoProps) {
  const data = `${ui.input} bg-transparent! px-1! text-[13px]! tabular-nums focus:ring-0`;
  return (
    <div role="group" aria-label={label} className="flex h-9 items-center gap-1 rounded-lg bg-slate-100 px-3 text-[13px] whitespace-nowrap text-slate-500
      transition-[background-color,box-shadow] focus-within:bg-white focus-within:ring-2 focus-within:ring-blue-300 hover:bg-slate-200/70">
      {label}
      <input type="date" aria-label={`${label}: de`} value={de} max={ate || undefined} className={data} onChange={e => onChange({ dateFrom: e.target.value })} />
      até
      <input type="date" aria-label={`${label}: até`} value={ate} min={de || undefined} className={data} onChange={e => onChange({ dateTo: e.target.value })} />
    </div>
  );
}
