import type { InputHTMLAttributes, ReactNode } from 'react';
import { Search, X } from 'lucide-react';
import { Botao } from './ui';
import { ui } from '../lib/estilos';

interface Props {
  chips?: ReactNode;
  children?: ReactNode;      // campos
  total: number;
  ativo: boolean;            // há filtro aplicado → mostra "Limpar filtros"
  onLimpar: () => void;
}

/** Barra de filtros única das listas: campos alinhados, chips e total. Sem bordas. */
export function BarraFiltros({ chips, children, total, ativo, onLimpar }: Props) {
  return (
    <section aria-label="Filtros" className="mb-4 rounded-xl bg-white p-4 shadow-sm">
      {children && <div className="flex flex-wrap items-end gap-3">{children}</div>}
      <div className={`flex min-h-8 flex-wrap items-center gap-2 ${children ? 'mt-4' : ''}`}>
        {chips}
        <span className="ml-auto flex items-center gap-1 text-sm text-slate-500">
          {ativo && <Botao tom="discreto" icone={X} className="h-8! px-2.5! text-xs!" onClick={onLimpar}>Limpar filtros</Botao>}
          {total} {total === 1 ? 'resultado' : 'resultados'}
        </span>
      </div>
    </section>
  );
}

export function CampoFiltro({ label, className = '', ...props }: InputHTMLAttributes<HTMLInputElement> & { label: string }) {
  return (
    <label className={`flex flex-col gap-1 text-xs font-medium text-slate-500 ${className}`}>
      {label}<input {...props} className={`${ui.input} w-full`} />
    </label>
  );
}

export function CampoBusca({ valor, onChange, placeholder }: { valor: string; onChange: (v: string) => void; placeholder: string }) {
  return (
    <label className="flex min-w-64 flex-1 flex-col gap-1 text-xs font-medium text-slate-500">
      Buscar
      <span className="relative">
        <Search size={16} aria-hidden className="pointer-events-none absolute top-3 left-3 text-slate-400" />
        <input type="search" value={valor} maxLength={100} placeholder={placeholder} onChange={e => onChange(e.target.value)}
          className={`${ui.input} w-full pl-9!`} />
      </span>
    </label>
  );
}

interface PeriodoProps { label: string; de: string; ate: string; onChange: (p: { dateFrom?: string; dateTo?: string }) => void; }

/** De/até num bloco só. */
export function Periodo({ label, de, ate, onChange }: PeriodoProps) {
  const data = `${ui.input} bg-transparent! px-1!`;
  return (
    <div role="group" aria-label={label} className="flex flex-col gap-1 text-xs font-medium text-slate-500">
      {label}
      <div className="flex h-10 items-center gap-1 rounded-xl bg-slate-100 px-2 focus-within:bg-white focus-within:ring-2 focus-within:ring-blue-200">
        <input type="date" aria-label={`${label}: de`} value={de} max={ate || undefined} className={`${data} focus:ring-0`}
          onChange={e => onChange({ dateFrom: e.target.value })} />
        <span className="text-slate-400">até</span>
        <input type="date" aria-label={`${label}: até`} value={ate} min={de || undefined} className={`${data} focus:ring-0`}
          onChange={e => onChange({ dateTo: e.target.value })} />
      </div>
    </div>
  );
}
