import type { Kpi } from '../components/FaixaKpis';
import type { Tom } from './tons';

/** Um card por status que tem registros (ou que está selecionado, para poder desmarcar). Status novo da API também aparece. */
export function kpis(mapa: Record<string, { label: string; tom: Tom }>, contagem: Record<string, number> | undefined, ativos: string[]): Kpi<string>[] {
  const extras = Object.keys(contagem ?? {}).filter(s => !(s in mapa));
  return [...Object.keys(mapa), ...extras]
    .map(valor => ({ valor, label: mapa[valor]?.label ?? valor, tom: mapa[valor]?.tom ?? 'cinza' as const, n: contagem?.[valor] ?? 0 }))
    .filter(k => k.n > 0 || ativos.includes(k.valor));
}
