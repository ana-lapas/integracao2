import { useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '../lib/api';
import { log } from '../lib/logger';

export interface SyncCustomersResult {
  total: number;
  inseridos: number;
  erros: number;
  duracao_s: number;
}

export interface SyncFullResult {
  orders_synced: number;
  payments_synced: number;
  duration_ms: number;
}

/**
 * Hook genérico para disparar um endpoint de sync da Eskolare.
 *
 * DRY: o Dashboard usa este hook 2× (customers e full), sem duplicar
 * a lógica de mutation/invalidate/log.
 *
 * @param endpoint  Ex: '/api/v1/eskolare/sync/customers'
 * @param queriesToInvalidate  Queries do TanStack que devem ser refeitas
 */
export function useEskolareSync<TResult = unknown>(
  endpoint: string,
  queriesToInvalidate: string[],
) {
  const qc = useQueryClient();

  return useMutation({
    mutationFn: async (): Promise<TResult> => {
      log.info('SYNC', `POST ${endpoint}`);
      const { data } = await api.post<TResult>(endpoint);
      log.info('SYNC', 'Concluído', data);
      return data;
    },
    onSuccess: () => {
      log.info('SYNC', 'Invalida cache', queriesToInvalidate);
      queriesToInvalidate.forEach(q => qc.invalidateQueries({ queryKey: [q] }));
    },
    onError: (e: any) => log.error('SYNC', 'Falha', e.message),
  });
}