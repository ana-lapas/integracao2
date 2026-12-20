import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { mensagemErro } from '../lib/apiError';
import type { SyncProductsResult } from '../types';
import { CONCILIACAO_KEY } from './useConciliacao';
import { CONTA_AZUL_STATUS_KEY } from './useContaAzulStatus';
import { useEskolareSync } from './useEskolareSync';
import { useSyncStreamMutation } from './useSyncStreamMutation';

const BASE = '/api/v1/eskolare/sync';

// Pedidos também refazem Clientes: a conferência usa o nome do pedido
export const useSyncClientes = () => useSyncStreamMutation(`${BASE}/customers/stream`, ['customers']);
export const useSyncPedidos = () => useSyncStreamMutation(`${BASE}/orders/stream`, ['orders', 'customers', CONTA_AZUL_STATUS_KEY]);
export const useSyncPagamentos = () => useSyncStreamMutation(`${BASE}/payments/stream`, ['payments', 'orders', CONTA_AZUL_STATUS_KEY]);
// Transações: mostram quando cada parcela é sacada (→ baixa automática, RN-02)
export const useSyncTransacoes = () => useSyncStreamMutation(`${BASE}/transactions/stream`, ['payments', CONCILIACAO_KEY, CONTA_AZUL_STATUS_KEY]);
export const useSyncProdutos = () => useEskolareSync<SyncProductsResult>(`${BASE}/products`, ['products']);

/** Passo 1 do Dashboard: baixa tudo, em ordem (pagamentos precisam dos pedidos). Para na primeira falha. */
export function useBaixarTudo() {
  const [etapa, setEtapa] = useState(0);
  const clientes = useSyncClientes();
  const pedidos = useSyncPedidos();
  const pagamentos = useSyncPagamentos();
  const transacoes = useSyncTransacoes();
  const produtos = useSyncProdutos();
  const etapas = [
    { nome: 'Clientes', rodar: () => clientes.mutation.mutateAsync(), progress: clientes.progress },
    { nome: 'Pedidos', rodar: () => pedidos.mutation.mutateAsync(), progress: pedidos.progress },
    { nome: 'Pagamentos', rodar: () => pagamentos.mutation.mutateAsync(), progress: pagamentos.progress },
    { nome: 'Transações', rodar: () => transacoes.mutation.mutateAsync(), progress: transacoes.progress },
    { nome: 'Produtos', rodar: () => produtos.mutateAsync(), progress: null },
  ];

  const mutation = useMutation<{ erros: number }, Error, void>({
    mutationFn: async () => {
      let erros = 0;
      for (const [i, e] of etapas.entries()) {
        setEtapa(i);
        try { erros += (await e.rodar()).erros; }
        catch (err) { throw new Error(`Falha em ${e.nome}: ${mensagemErro(err)}`, { cause: err }); }
      }
      return { erros };
    },
  });

  return { mutation, etapas: etapas.map(e => e.nome), etapa, progress: etapas[etapa].progress };
}
