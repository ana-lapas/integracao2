/** Classes Tailwind compartilhadas pelas telas. Fonte única do visual (sem preflight: tudo explícito). */
const campo = 'box-border h-9 rounded-lg border-0 px-3 font-sans text-sm text-slate-800 outline-none transition-[background-color,box-shadow] '
  + 'placeholder:text-slate-500 focus:bg-white focus:ring-2 focus:ring-blue-300 disabled:opacity-60';
const th = 'bg-slate-100 px-2 py-2.5 2xl:px-3 text-left text-xs font-semibold whitespace-nowrap text-slate-600';

export const ui = {
  pagina: 'mx-auto box-border max-w-[1600px] px-6 pt-5 pb-32 font-sans text-slate-800',
  card: 'box-border rounded-xl bg-white p-5 shadow-sm',
  h2: 'mt-0 mb-1 text-lg font-semibold',
  texto: 'mt-0 mb-4 text-sm text-slate-500',
  link: 'font-medium text-blue-700 no-underline hover:underline',
  /** Campos (filtros, formulários, selects): fundo suave, sem borda */
  input: `${campo} bg-slate-100 hover:bg-slate-200/70`,
  /** Números que se comparam na vertical: R$, CPF, datas, parcelas, códigos */
  num: 'tabular-nums whitespace-nowrap',
  tabela: 'w-full border-collapse text-sm',
  /** Cabeçalho das listas (dentro de <Tabela>): fixo abaixo do topo ou dentro da caixa com rolagem */
  th: `${th} first:pl-3 sticky top-(--th-topo) z-10 shadow-[inset_0_-1px_0_var(--color-slate-200)]`,
  td: 'border-0 border-t border-solid border-slate-100 px-2 py-2.5 first:pl-3 2xl:px-3',
  linha: 'group transition-colors duration-150 hover:bg-slate-50',
  /** Marca lateral sem deslocar o conteúdo */
  linhaMarcada: 'bg-blue-50/70 shadow-[inset_3px_0_0_var(--color-blue-500)]',
  /** Tabelas pequenas dentro de painéis: sem cabeçalho fixo */
  tabelaBoxSimples: 'overflow-x-auto rounded-lg bg-slate-50',
  thSimples: th,
  erro: 'my-2 rounded-lg bg-red-50 px-4 py-2.5 text-sm text-red-700',
  aviso: 'my-2 rounded-lg bg-amber-50 px-4 py-2.5 text-sm text-amber-800',
  secao: 'mb-5',
  h3: 'mt-0 mb-2 border-0 border-b border-solid border-slate-200 pb-1 text-[15px] font-semibold',
};
