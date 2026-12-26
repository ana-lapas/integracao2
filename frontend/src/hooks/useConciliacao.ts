import { useCallback, useEffect, useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { api } from '../lib/api';
import type { CaStatus, ConciliacaoPage, ContextoPagamento, EstadoConciliacao, ReconStatus, TransacaoEskolare } from '../types';

export const CONCILIACAO_KEY = 'conciliacao';
const BASE = '/api/v1/conciliacao-eskolare';
export const PAGE_SIZE = 50;
const DEBOUNCE_MS = 300;
const STALE_MS = 60_000;   // igual ao cache do backend

/** Chave da parcela: o batch é o pagamento inteiro, então só o uid não basta. */
export const chaveParcela = (batchUid: string, installment: number) => `${batchUid}:${installment}`;

/**
 * Lista da conciliação. Filtros e página ficam na URL (`?busca=&estado=&pagina=`; `recon`, `batch` e `ca` antigos
 * continuam valendo): o suporte
 * manda o link e a outra pessoa vê a mesma coisa.
 */
export function useConciliacao() {
  const [params, setParams] = useSearchParams();
  const busca = params.get('busca') ?? '';
  const recon = params.getAll('recon') as ReconStatus[];
  const batch = params.getAll('batch');
  const ca = params.getAll('ca') as CaStatus[];
  const estado = params.getAll('estado') as EstadoConciliacao[];
  const pagina = Math.max(1, Number(params.get('pagina')) || 1);

  // Digitação local + debounce: a URL (e a busca no servidor) só muda 300 ms depois da última tecla
  const [texto, setTexto] = useState(busca);
  const [buscaVista, setBuscaVista] = useState(busca);
  if (busca !== buscaVista) {
    setBuscaVista(busca);
    if (busca !== texto.trim()) setTexto(busca);   // URL mudou por fora (voltar, link, limpar filtros)
  }

  const mudar = useCallback((patch: { busca?: string; recon?: string[]; batch?: string[]; ca?: string[]; estado?: string[]; pagina?: number }) => {
    setParams(atual => {
      const p = new URLSearchParams(atual);
      if (patch.busca !== undefined) { if (patch.busca.trim()) p.set('busca', patch.busca.trim()); else p.delete('busca'); }
      for (const [chave, valores] of [['recon', patch.recon], ['batch', patch.batch], ['ca', patch.ca], ['estado', patch.estado]] as const) {
        if (valores) { p.delete(chave); valores.forEach(v => p.append(chave, v)); }
      }
      // Mudou filtro → volta à 1ª página
      const pg = patch.pagina ?? 1;
      if (pg > 1) p.set('pagina', String(pg)); else p.delete('pagina');
      return p;
    }, { replace: true });
  }, [setParams]);

  useEffect(() => {
    if (texto.trim() === busca) return;
    const t = setTimeout(() => mudar({ busca: texto }), DEBOUNCE_MS);
    return () => clearTimeout(t);
  }, [texto, busca, mudar]);

  const lista = useQuery({
    queryKey: [CONCILIACAO_KEY, 'lista', { busca, recon, batch, ca, estado, pagina }],
    queryFn: async () => (await api.get<ConciliacaoPage>(`${BASE}/pagamentos`, {
      params: {
        limit: PAGE_SIZE, offset: (pagina - 1) * PAGE_SIZE,
        ...(busca && { busca }), ...(recon.length && { recon_status: recon }), ...(batch.length && { batch_status: batch }),
        ...(ca.length && { ca_status: ca }), ...(estado.length && { estado }),
      },
      paramsSerializer: { indexes: null },   // recon_status=a&recon_status=b (list[str] no FastAPI)
    })).data,
    placeholderData: keepPreviousData,
    staleTime: STALE_MS,
  });

  // Grupos de parcelas abertos (todos começam fechados: abrir busca as transações, só então)
  const [abertos, setAbertos] = useState<ReadonlySet<string>>(new Set());
  const estaAberto = useCallback((chave: string) => abertos.has(chave), [abertos]);
  const alternarLinha = useCallback((chave: string) => setAbertos(s => alternarEm(s, chave)), []);

  // Pagamentos recolhidos (todos começam abertos: o pagamento é só o cabeçalho dos grupos)
  const [recolhidos, setRecolhidos] = useState<ReadonlySet<string>>(new Set());
  const alternarPagamento = useCallback((uid: string) => setRecolhidos(s => alternarEm(s, uid)), []);

  const [selecionado, setSelecionado] = useState<string | null>(null);

  return {
    lista, filtros: { busca, recon, batch, ca, estado, pagina }, texto, setTexto, mudar,
    estaAberto, alternarLinha, recolhidos, alternarPagamento, selecionado, setSelecionado,
  };
}

/** Painel lateral: só busca quando um pagamento é aberto. */
export function useContextoPagamento(code: string | null) {
  return useQuery({
    queryKey: [CONCILIACAO_KEY, 'pagamento', code],
    queryFn: async () => (await api.get<ContextoPagamento>(`${BASE}/pagamentos/${encodeURIComponent(code ?? '')}`)).data,
    enabled: !!code,
    staleTime: STALE_MS,
  });
}

/** Transações das parcelas de um grupo, numa chamada, só quando o grupo é aberto (nunca no carregamento). */
export function useTransacoesGrupo(batchUid: string, installments: number[], aberto: boolean) {
  return useQuery({
    queryKey: [CONCILIACAO_KEY, 'transacoes', batchUid, installments],
    queryFn: async () => (await api.get<{ results: Record<string, TransacaoEskolare[]> }>(
      `${BASE}/parcelas/${batchUid}/transacoes`, { params: { installment: installments }, paramsSerializer: { indexes: null } },
    )).data.results,
    enabled: aberto,
    staleTime: STALE_MS,
  });
}

function alternarEm(s: ReadonlySet<string>, v: string): ReadonlySet<string> {
  const n = new Set(s);
  if (n.has(v)) n.delete(v); else n.add(v);
  return n;
}
