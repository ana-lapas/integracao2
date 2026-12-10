import { useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '../lib/api';
import { useSyncStreamMutation } from './useSyncStreamMutation';
import { CONTA_AZUL_STATUS_KEY } from './useContaAzulStatus';

const INVALIDATE = ['payments', 'orders', CONTA_AZUL_STATUS_KEY];

/** Envia os pagamentos escolhidos ao Conta Azul (SSE). Serve para 1 ou vários. */
export const useEnviarPayments = () =>
  useSyncStreamMutation<{ payment_uids: string[] }>('/api/v1/conta-azul/sync/bulk', INVALIDATE);

/** Ignorar (soft delete) ou restaurar um pagamento. */
export function useAlterarPayment() {
  const qc = useQueryClient();
  return useMutation<unknown, Error, { uid: string; acao: 'ignorar' | 'restaurar' }>({
    mutationFn: ({ uid, acao }) => api.post(`/api/v1/conta-azul/payments/${uid}/${acao}`),
    onSuccess: () => Promise.all(INVALIDATE.map(k => qc.invalidateQueries({ queryKey: [k] }))),
  });
}
