import { useEffect } from 'react';
import type { ButtonHTMLAttributes, ReactNode } from 'react';
import { envioStatus } from '../lib/envioStatus';
import { ui } from '../lib/estilos';
import type { SyncStatus } from '../types';

const BOTAO = {
  primario: 'border-transparent bg-blue-600 text-white enabled:hover:bg-blue-700',
  neutro: 'border-slate-200 bg-white text-slate-700 enabled:hover:bg-slate-50',
  icone: 'border-transparent bg-transparent px-1.5! enabled:hover:bg-slate-200',
};

/** Botão padrão. `type="button"` evita submit acidental. */
export function Botao({ tom = 'neutro', className = '', ...props }:
  ButtonHTMLAttributes<HTMLButtonElement> & { tom?: keyof typeof BOTAO }) {
  return (
    <button type="button" {...props}
      className={`cursor-pointer rounded-lg border px-3 py-1.5 font-sans text-sm disabled:cursor-not-allowed disabled:opacity-50 ${BOTAO[tom]} ${className}`} />
  );
}

/** Pílula de filtro (liga/desliga). */
export function Chip({ ativo, onClick, children }: { ativo: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button type="button" aria-pressed={ativo} onClick={onClick}
      className={`cursor-pointer rounded-full border border-transparent px-3 py-1 font-sans text-xs font-medium ${
        ativo ? 'bg-blue-100 text-blue-800' : 'bg-slate-100 text-slate-600 hover:bg-slate-200'}`}>
      {children}
    </button>
  );
}

/** Card de contagem do topo. `cor` = faixa do status. */
export function CardResumo({ titulo, valor, cor }: { titulo: string; valor: ReactNode; cor?: string }) {
  return (
    <div className={`${ui.card} min-w-32`}>
      <div className="flex items-center gap-1.5 text-xs text-slate-500">
        {cor && <span className="size-2 rounded-full" style={{ background: cor }} />}{titulo}
      </div>
      <strong className="text-xl">{valor}</strong>
    </div>
  );
}

export function EnvioBadge({ status, title }: { status: SyncStatus | null; title?: string }) {
  const { label, classe } = envioStatus(status);
  return <span title={title} className={`rounded-full px-2 py-0.5 text-xs font-medium whitespace-nowrap ${classe}`}>{label}</span>;
}

interface PaginacaoProps { offset: number; total: number; tamanho: number; onChange: (offset: number) => void; }

export function Paginacao({ offset, total, tamanho, onChange }: PaginacaoProps) {
  const pagina = Math.floor(offset / tamanho) + 1;
  const paginas = Math.max(1, Math.ceil(total / tamanho));
  return (
    <div className="mt-3 flex items-center gap-3 text-sm text-slate-600">
      <Botao disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - tamanho))}>‹ Anterior</Botao>
      <span>Página {pagina} de {paginas}</span>
      <Botao disabled={pagina >= paginas} onClick={() => onChange(offset + tamanho)}>Próxima ›</Botao>
    </div>
  );
}

interface PainelProps { titulo: ReactNode; rotulo: string; onClose: () => void; children: ReactNode; modo?: 'drawer' | 'modal'; }

const PAINEL = {
  drawer: 'top-0 right-0 bottom-0 w-[560px] max-w-full rounded-l-lg',
  modal: 'top-1/2 left-1/2 max-h-[90vh] w-[480px] max-w-[calc(100vw-2rem)] -translate-x-1/2 -translate-y-1/2 rounded-lg',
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
          <h2 className="m-0 text-lg font-semibold">{titulo}</h2>
          <Botao tom="icone" onClick={onClose} aria-label="Fechar">✕</Botao>
        </div>
        {children}
      </aside>
    </>
  );
}
