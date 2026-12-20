import { useCallback, useEffect, useMemo, useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { api } from '../lib/api';
import { precisaAtencao } from '../lib/conciliacao';
import type { CaStatus, ConciliacaoPage, ContextoPagamento, ReconStatus, TransacaoEskolare } from '../types';

export const CONCILIACAO_KEY = 'conciliacao';
const BASE = '/api/v1/conciliacao-eskolare';
export const PAGE_SIZE = 50;
const DEBOUNCE_MS = 300;
const STALE_MS = 60_000;   // igual ao cache do backend

/** Chave da parcela: o batch é o pagamento inteiro, então só o uid não basta. */
export const chaveParcela = (batchUid: string, installment: number) => `${batchUid}:${installment}`;

/**
 * Lista da conciliação. Filtros e página ficam na URL (`?busca=&recon=&batch=&ca=&pagina=`): o suporte
 * manda o link e a outra pessoa vê a mesma coisa.
 */
export function useConciliacao() {
  const [params, setParams] = useSearchParams();
  const busca = params.get('busca') ?? '';
  const recon = params.getAll('recon') as ReconStatus[];
  const batch = params.getAll('batch');
  const ca = params.getAll('ca') as CaStatus[];
  const pagina = Math.max(1, Number(params.get('pagina')) || 1);

  // Digitação local + debounce: a URL (e a busca no servidor) só muda 300 ms depois da última tecla
  const [texto, setTexto] = useState(busca);
  const [buscaVista, setBuscaVista] = useState(busca);
  if (busca !== buscaVista) {
    setBuscaVista(busca);
    if (busca !== texto.trim()) setTexto(busca);   // URL mudou por fora (voltar, link, limpar filtros)
  }

  const mudar = useCallback((patch: { busca?: string; recon?: string[]; batch?: string[]; ca?: string[]; pagina?: number }) => {
    setParams(atual => {
      const p = new URLSearchParams(atual);
      if (patch.busca !== undefined) { if (patch.busca.trim()) p.set('busca', patch.busca.trim()); else p.delete('busca'); }
      for (const [chave, valores] of [['recon', patch.recon], ['batch', patch.batch], ['ca', patch.ca]] as const) {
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
    queryKey: [CONCILIACAO_KEY, 'lista', { busca, recon, batch, ca, pagina }],
    queryFn: async () => (await api.get<ConciliacaoPage>(`${BASE}/pagamentos`, {
      params: {
        limit: PAGE_SIZE, offset: (pagina - 1) * PAGE_SIZE,
        ...(busca && { busca }), ...(recon.length && { recon_status: recon }), ...(batch.length && { batch_status: batch }),
        ...(ca.length && { ca_status: ca }),
      },
      paramsSerializer: { indexes: null },   // recon_status=a&recon_status=b (list[str] no FastAPI)
    })).data,
    placeholderData: keepPreviousData,
    staleTime: STALE_MS,
  });

  // Abertas por padrão: só as parcelas que não estão OK. O clique do usuário prevalece (abre ou fecha).
  const [escolhas, setEscolhas] = useState<Map<string, boolean>>(new Map());
  const padrao = useMemo(() => {
    const abertas = new Set<string>();
    for (const pg of lista.data?.results ?? []) {
      for (const p of pg.parcelas) if (precisaAtencao(p.recon_status)) abertas.add(chaveParcela(p.batch_uid, p.installment));
    }
    return abertas;
  }, [lista.data]);
  const estaAberta = useCallback((chave: string) => escolhas.get(chave) ?? padrao.has(chave), [escolhas, padrao]);
  const alternarParcela = useCallback((chave: string) =>
    setEscolhas(m => new Map(m).set(chave, !(m.get(chave) ?? padrao.has(chave)))), [padrao]);

  // Grupos recolhidos (todos começam abertos: o pagamento é só o cabeçalho das parcelas)
  const [recolhidos, setRecolhidos] = useState<Set<string>>(new Set());
  const alternarGrupo = useCallback((uid: string) => setRecolhidos(s => {
    const n = new Set(s);
    if (n.has(uid)) n.delete(uid); else n.add(uid);
    return n;
  }), []);

  const [selecionado, setSelecionado] = useState<string | null>(null);

  return {
    lista, filtros: { busca, recon, batch, ca, pagina }, texto, setTexto, mudar,
    estaAberta, alternarParcela, recolhidos, alternarGrupo, selecionado, setSelecionado,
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

/** Transações de uma parcela: só quando a linha é expandida (nunca no carregamento da lista). */
export function useTransacoesParcela(batchUid: string, installment: number, aberta: boolean) {
  return useQuery({
    queryKey: [CONCILIACAO_KEY, 'transacoes', batchUid, installment],
    queryFn: async () =>
      (await api.get<{ results: TransacaoEskolare[] }>(`${BASE}/parcelas/${batchUid}/${installment}/transacoes`)).data.results,
    enabled: aberta,
    staleTime: STALE_MS,
  });
}
