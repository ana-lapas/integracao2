/** Classes Tailwind compartilhadas pelas telas. Fonte única do visual (sem preflight: tudo explícito). */
const campo = 'box-border h-10 rounded-xl border-0 px-3 font-sans text-sm text-slate-800 outline-none '
  + 'placeholder:text-slate-400 focus:bg-white focus:ring-2 focus:ring-blue-200 disabled:opacity-60';

export const ui = {
  pagina: 'mx-auto box-border max-w-[1600px] p-6 pb-32 font-sans text-slate-800',
  card: 'box-border rounded-xl border border-slate-200 bg-white p-5 shadow-sm',
  h2: 'mt-0 mb-1 text-lg font-semibold',
  texto: 'mt-0 mb-4 text-sm text-slate-500',
  link: 'font-medium text-blue-600 no-underline hover:underline',
  /** Campos (filtros, formulários, selects): fundo suave, sem borda */
  input: `${campo} bg-slate-100`,
  tabelaBox: 'overflow-x-auto rounded-xl border border-slate-200 bg-white shadow-sm',
  tabela: 'w-full border-collapse text-sm',
  th: 'bg-slate-100 px-3 py-3 text-left text-xs font-semibold whitespace-nowrap text-slate-600',
  td: 'border-0 border-t border-solid border-slate-200 px-3 py-2.5',
  linha: 'group hover:bg-slate-50',
  erro: 'my-2 rounded-xl bg-red-50 px-4 py-2.5 text-sm text-red-700',
  aviso: 'my-2 rounded-xl bg-amber-50 px-4 py-2.5 text-sm text-amber-800',
  secao: 'mb-5',
  h3: 'mt-0 mb-2 border-0 border-b border-solid border-slate-200 pb-1 text-[15px] font-semibold',
};
