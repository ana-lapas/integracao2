/** Paleta dos badges suaves: fundo translúcido, texto escuro (contraste ≥ 4,5:1) e ponto. Fonte única. */
export const TONS = {
  azul:     { fundo: 'bg-blue-500/10',    texto: 'text-blue-800',    ponto: 'bg-blue-500' },
  violeta:  { fundo: 'bg-violet-500/10',  texto: 'text-violet-800',  ponto: 'bg-violet-500' },
  verde:    { fundo: 'bg-emerald-500/12', texto: 'text-emerald-800', ponto: 'bg-emerald-500' },
  ciano:    { fundo: 'bg-cyan-500/12',    texto: 'text-cyan-800',    ponto: 'bg-cyan-500' },
  ambar:    { fundo: 'bg-amber-500/15',   texto: 'text-amber-800',   ponto: 'bg-amber-500' },
  laranja:  { fundo: 'bg-orange-500/12',  texto: 'text-orange-800',  ponto: 'bg-orange-500' },
  vermelho: { fundo: 'bg-red-500/10',     texto: 'text-red-800',     ponto: 'bg-red-500' },
  cinza:    { fundo: 'bg-slate-500/10',   texto: 'text-slate-600',   ponto: 'bg-slate-400' },
} as const;

export type Tom = keyof typeof TONS;
