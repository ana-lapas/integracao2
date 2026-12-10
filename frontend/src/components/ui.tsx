import { useCallback, useEffect, useRef, useState } from 'react';
import type { ButtonHTMLAttributes, ReactNode } from 'react';
import { X } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import { envioStatus } from '../lib/envioStatus';
import { ui } from '../lib/estilos';
import { PainelContext } from '../lib/painel';
import { SISTEMAS } from '../lib/sistemas';
import type { Sistema } from '../lib/sistemas';
import { TONS } from '../lib/tons';
import type { Tom } from '../lib/tons';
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
      className={`inline-flex h-9 cursor-pointer items-center justify-center gap-2 rounded-lg border-0 px-4 font-sans text-sm font-medium whitespace-nowrap
        transition-[background-color,color,transform] duration-150 enabled:active:scale-[.98]
        focus-visible:ring-2 focus-visible:ring-blue-400 focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-50 ${BOTAO[tom]} ${className}`}>
      {Icone && <Icone size={16} aria-hidden />}{children}
    </button>
  );
}

/** Cabeçalho das páginas: título, explicação curta e a ação principal à direita. */
export function Cabecalho({ icone: Icone, titulo, descricao, children }:
  { icone: LucideIcon; titulo: string; descricao?: ReactNode; children?: ReactNode }) {
  return (
    <header className="mb-3 flex items-start justify-between gap-6 max-md:flex-wrap">
      <div className="min-w-0">
        <h1 className="m-0 flex items-center gap-2 text-xl font-semibold tracking-tight"><Icone size={20} className="text-slate-400" aria-hidden />{titulo}</h1>
        {descricao && <p className="mt-0.5 mb-0 text-[13px] text-slate-500">{descricao}</p>}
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
        <div className={`h-full rounded-full bg-blue-500 transition-all duration-300 ${temTotal ? '' : 'w-1/3 animate-pulse'}`}
          style={temTotal ? { width: `${pct}%` } : undefined} />
      </div>
      <div className="mt-1 tabular-nums">{rotulo}{temTotal && ` ${progress.atual} de ${progress.total}`}</div>
    </div>
  );
}

/** Pílula liga/desliga para opções que não têm contagem (as que têm ficam em FaixaKpis). */
export function Chip({ ativo, onClick, children }: { ativo: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button type="button" aria-pressed={ativo} onClick={onClick}
      className={`cursor-pointer rounded-full border-0 px-3.5 py-1.5 font-sans text-xs font-medium whitespace-nowrap transition-colors duration-150
        focus-visible:ring-2 focus-visible:ring-blue-400 focus-visible:outline-none ${
        ativo ? 'bg-blue-500/12 text-blue-800' : 'bg-slate-100 text-slate-600 hover:bg-slate-200'}`}>
      {children}
    </button>
  );
}

/** Badge suave, único em todo o sistema. `ponto={false}` para etiquetas que não são status. */
export function Badge({ tom, title, ponto = true, icone: Icone, children }:
  { tom: Tom; title?: string; ponto?: boolean; icone?: LucideIcon; children: ReactNode }) {
  const t = TONS[tom];
  return (
    <span title={title} className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-xs font-medium whitespace-nowrap ${t.fundo} ${t.texto}`}>
      {Icone ? <Icone size={12} aria-hidden /> : ponto && <span aria-hidden className={`size-1.5 rounded-full ${t.ponto}`} />}{children}
    </span>
  );
}

/** Selo de um sistema: sempre com o ícone e a cor dele. */
export function SeloSistema({ sistema, title }: { sistema: Sistema; title?: string }) {
  const { nome, tom, icone } = SISTEMAS[sistema];
  return <Badge tom={tom} icone={icone} title={title}>{nome}</Badge>;
}

export function EnvioBadge({ status, title }: { status: string | null; title?: string }) {
  const { label, tom } = envioStatus(status);
  return <Badge tom={tom} title={title}>{label}</Badge>;
}

/**
 * Caixa das listas, com cabeçalho fixo. Cabendo na largura, quem rola é a página e o cabeçalho
 * para abaixo do topo. Não cabendo, a caixa ganha rolagem própria (e o cabeçalho para no alto dela):
 * `sticky` não atravessa um elemento com overflow, por isso os dois modos.
 */
export function Tabela({ atualizando = false, children }: { atualizando?: boolean; children: ReactNode }) {
  const caixa = useRef<HTMLDivElement>(null);
  const [cabe, setCabe] = useState(true);
  useEffect(() => {
    const el = caixa.current, tabela = el?.querySelector('table');
    if (!el || !tabela) return;
    const medir = () => setCabe(tabela.offsetWidth <= el.clientWidth + 1);
    const ro = new ResizeObserver(medir);
    ro.observe(el); ro.observe(tabela);
    return () => ro.disconnect();
  }, []);
  return (
    <div ref={caixa} aria-busy={atualizando} style={{ '--th-topo': cabe ? 'var(--topo)' : '0px' } as React.CSSProperties}
      className={`relative rounded-xl bg-white shadow-sm transition-opacity duration-150 ${cabe ? 'overflow-clip' : 'max-h-[75vh] overflow-auto'} ${atualizando ? 'opacity-60' : ''}`}>
      <table className={ui.tabela}>{children}</table>
    </div>
  );
}

interface PaginacaoProps { offset: number; total: number; tamanho: number; onChange: (offset: number) => void; }

export function Paginacao({ offset, total, tamanho, onChange }: PaginacaoProps) {
  const pagina = Math.floor(offset / tamanho) + 1;
  const paginas = Math.max(1, Math.ceil(total / tamanho));
  return (
    <div className="mt-4 flex items-center justify-center gap-3 text-sm text-slate-500 tabular-nums">
      <Botao disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - tamanho))}>‹ Anterior</Botao>
      <span>Página {pagina} de {paginas}</span>
      <Botao disabled={pagina >= paginas} onClick={() => onChange(offset + tamanho)}>Próxima ›</Botao>
    </div>
  );
}

interface PainelProps { titulo: ReactNode; rotulo: string; onClose: () => void; children: ReactNode; }

const SAIDA_MS = 150;

/** Painel lateral sobre a página. Fecha com Esc, no X e no clique fora, sempre com a animação de saída. */
export function Painel({ titulo, rotulo, onClose, children }: PainelProps) {
  const [saindo, setSaindo] = useState(false);
  const fechar = useCallback(() => {
    setSaindo(true);
    setTimeout(onClose, window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : SAIDA_MS);
  }, [onClose]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && fechar();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [fechar]);

  return (
    <PainelContext.Provider value={fechar}>
      <div onClick={fechar} className={`fixed inset-0 z-[900] animate-fundo bg-slate-900/30 transition-opacity duration-150 ${saindo ? 'opacity-0' : ''}`} />
      <aside role="dialog" aria-modal="true" aria-label={rotulo}
        className={`fixed top-0 right-0 bottom-0 z-[901] box-border w-[560px] max-w-full animate-drawer overflow-y-auto rounded-l-xl bg-white p-6 font-sans text-slate-800 shadow-xl
          transition-[opacity,transform] duration-150 ease-in ${saindo ? 'translate-x-10 opacity-0' : ''}`}>
        <div className="mb-4 flex items-center justify-between">
          <h2 className={`${ui.h2} mb-0!`}>{titulo}</h2>
          <Botao tom="discreto" className="px-2!" onClick={fechar} aria-label="Fechar"><X size={18} aria-hidden /></Botao>
        </div>
        {children}
      </aside>
    </PainelContext.Provider>
  );
}
