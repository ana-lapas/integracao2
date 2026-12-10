import { ui } from '../lib/estilos';

const LARGURAS = ['w-3/4', 'w-1/2', 'w-2/3', 'w-5/6', 'w-2/5'];

/** Linhas-esqueleto com o formato da lista: a tela não pula quando os dados chegam. */
export function EsqueletoTabela({ colunas, rotulo }: { colunas: number; rotulo: string }) {
  return (
    <div role="status" className="overflow-hidden rounded-xl bg-white shadow-sm">
      <span className="sr-only">{rotulo}</span>
      <div aria-hidden className="h-9 bg-slate-100" />
      {Array.from({ length: 10 }, (_, l) => (
        <div key={l} aria-hidden className="flex gap-4 border-0 border-t border-solid border-slate-100 px-3 py-3.5">
          {Array.from({ length: colunas }, (_, c) => (
            <div key={c} className="flex-1"><div className={`h-3 animate-pulse rounded bg-slate-200 ${LARGURAS[(l + c) % LARGURAS.length]}`} /></div>
          ))}
        </div>
      ))}
    </div>
  );
}

/** Mesma ideia para cards e painéis. */
export function EsqueletoBloco({ rotulo, linhas = 4 }: { rotulo: string; linhas?: number }) {
  return (
    <div role="status" className="flex flex-col gap-3 py-2">
      <span className={ui.texto + ' mb-0!'}>{rotulo}</span>
      {Array.from({ length: linhas }, (_, i) => (
        <div key={i} aria-hidden className={`h-4 animate-pulse rounded bg-slate-200 ${LARGURAS[i % LARGURAS.length]}`} />
      ))}
    </div>
  );
}
