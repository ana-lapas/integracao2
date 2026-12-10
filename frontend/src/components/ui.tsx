import { useEffect } from 'react';
import type { ButtonHTMLAttributes, ReactNode } from 'react';
import { FlaskConical, X } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import { envioStatus } from '../lib/envioStatus';
import { ui } from '../lib/estilos';
import type { SyncProgress } from '../types';

const BOTAO = {
  azul: 'bg-blue-600 text-white shadow-sm enabled:hover:bg-blue-700',
  verde: 'bg-emerald-600 text-white shadow-sm enabled:hover:bg-emerald-700',
  neutro: 'bg-slate-100 text-slate-700 enabled:hover:bg-slate-200',
  discreto: 'bg-transparent text-slate-500 enabled:hover:bg-slate-100 enabled:hover:text-slate-700',
};

/** Botão padrão. Azul = traz dados para o banco; verde = Conta Azul. `type="button"` evita submit acidental. */
export function Botao({ tom = 'neutro', icone: Icone, className = '', children, ...props }:
  ButtonHTMLAttributes<HTMLButtonElement> & { tom?: keyof typeof BOTAO; icone?: LucideIcon }) {
  return (
    <button type="button" {...props}
      className={`inline-flex h-10 cursor-pointer items-center justify-center gap-2 rounded-xl border-0 px-4 font-sans text-sm font-medium whitespace-nowrap
        focus-visible:ring-2 focus-visible:ring-blue-300 focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-50 ${BOTAO[tom]} ${className}`}>
      {Icone && <Icone size={16} aria-hidden />}{children}
    </button>
  );
}

/** Cabeçalho das páginas: título, explicação curta e a ação principal à direita. */
export function Cabecalho({ icone: Icone, titulo, descricao, children }:
  { icone: LucideIcon; titulo: string; descricao?: ReactNode; children?: ReactNode }) {
  return (
    <header className="mb-6 flex flex-wrap items-start justify-between gap-4">
      <div className="max-w-3xl">
        <h1 className="m-0 flex items-center gap-2 text-2xl font-semibold"><Icone size={24} className="text-slate-400" aria-hidden />{titulo}</h1>
        {descricao && <p className="mt-1 mb-0 text-sm text-slate-500">{descricao}</p>}
      </div>
      {children}
    </header>
  );
}

export function Progresso({ progress, rotulo }: { progress?: SyncProgress | null; rotulo?: string }) {
  const temTotal = !!progress && progress.total > 0;
  const pct = temTotal ? Math.round((progress.atual / progress.total) * 100) : 0;
  return (
    <div className="w-full min-w-48 text-xs text-slate-500" role="progressbar" aria-label={rotulo ?? 'Progresso'}
      aria-valuenow={temTotal ? pct : undefined} aria-valuemin={0} aria-valuemax={100}>
      <div className="h-1.5 overflow-hidden rounded-full bg-slate-200">
        <div className={`h-full rounded-full bg-blue-500 transition-all ${temTotal ? '' : 'w-1/3 animate-pulse'}`}
          style={temTotal ? { width: `${pct}%` } : undefined} />
      </div>
      <div className="mt-1">{rotulo}{temTotal ? ` ${progress.atual}/${progress.total}` : ' aguardando…'}</div>
    </div>
  );
}

/** Pílula de filtro (liga/desliga). */
export function Chip({ ativo, onClick, children }: { ativo: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button type="button" aria-pressed={ativo} onClick={onClick}
      className={`cursor-pointer rounded-full border-0 px-3.5 py-1.5 font-sans text-xs font-medium transition-colors
        focus-visible:ring-2 focus-visible:ring-blue-300 focus-visible:outline-none ${
        ativo ? 'bg-blue-100 text-blue-700' : 'bg-slate-100 text-slate-500 hover:bg-slate-200'}`}>
      {children}
    </button>
  );
}

/** Card de contagem do topo. `cor` = bolinha do status. */
export function CardResumo({ titulo, valor, cor }: { titulo: string; valor: ReactNode; cor?: string }) {
  return (
    <div className="box-border min-w-36 rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
      <div className="flex items-center gap-1.5 text-xs text-slate-500">
        {cor && <span className="size-2 rounded-full" style={{ background: cor }} />}{titulo}
      </div>
      <strong className="text-xl">{valor}</strong>
    </div>
  );
}

export function Badge({ classe, title, children }: { classe: string; title?: string; children: ReactNode }) {
  return <span title={title} className={`rounded-full px-2.5 py-0.5 text-xs font-medium whitespace-nowrap ${classe}`}>{children}</span>;
}

export function EnvioBadge({ status, title }: { status: string | null; title?: string }) {
  const { label, classe } = envioStatus(status);
  return <Badge classe={classe} title={title}>{label}</Badge>;
}

/** Aparece ao lado de todo botão de envio enquanto CONTA_AZUL_DRY_RUN=true. */
export function SeloSimulacao() {
  return (
    <span title="CONTA_AZUL_DRY_RUN=true: nada é enviado ao Conta Azul"
      className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2.5 py-1 text-xs font-medium whitespace-nowrap text-amber-800">
      <FlaskConical size={12} aria-hidden /> modo simulação
    </span>
  );
}

interface PaginacaoProps { offset: number; total: number; tamanho: number; onChange: (offset: number) => void; }

export function Paginacao({ offset, total, tamanho, onChange }: PaginacaoProps) {
  const pagina = Math.floor(offset / tamanho) + 1;
  const paginas = Math.max(1, Math.ceil(total / tamanho));
  return (
    <div className="mt-4 flex items-center justify-center gap-3 text-sm text-slate-500">
      <Botao disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - tamanho))}>‹ Anterior</Botao>
      <span>Página {pagina} de {paginas}</span>
      <Botao disabled={pagina >= paginas} onClick={() => onChange(offset + tamanho)}>Próxima ›</Botao>
    </div>
  );
}

interface PainelProps { titulo: ReactNode; rotulo: string; onClose: () => void; children: ReactNode; modo?: 'drawer' | 'modal'; }

const PAINEL = {
  drawer: 'top-0 right-0 bottom-0 w-[560px] max-w-full rounded-l-xl',
  modal: 'top-1/2 left-1/2 max-h-[90vh] w-[480px] max-w-[calc(100vw-2rem)] -translate-x-1/2 -translate-y-1/2 rounded-xl',
};

/** Painel sobre a página: drawer lateral ou modal central. Fecha com Esc e clique fora. */
export function Painel({ titulo, rotulo, onClose, children, modo = 'drawer' }: PainelProps) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  return (
    <>
      <div onClick={onClose} className="fixed inset-0 z-[900] bg-slate-900/30" />
      <aside role="dialog" aria-modal="true" aria-label={rotulo}
        className={`fixed z-[901] box-border overflow-y-auto bg-white p-6 font-sans text-slate-800 shadow-xl ${PAINEL[modo]}`}>
        <div className="mb-4 flex items-center justify-between">
          <h2 className={`${ui.h2} mb-0!`}>{titulo}</h2>
          <Botao tom="discreto" className="px-2!" onClick={onClose} aria-label="Fechar"><X size={18} aria-hidden /></Botao>
        </div>
        {children}
      </aside>
    </>
  );
}
