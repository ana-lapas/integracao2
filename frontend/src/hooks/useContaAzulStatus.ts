import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../lib/api';
import type { ContaAzulStatus } from '../types';

export const CONTA_AZUL_STATUS_KEY = 'conta-azul-status';
export const CONTA_AZUL_CONFIG_KEY = 'conta-azul-configuracoes';
export const SYNC_CONTA_AZUL_ENDPOINT = '/api/v1/conta-azul/sync/stream';

/** Conexão OAuth + contagens de envio (só lê o banco; não chama o Conta Azul). */
export function useContaAzulStatus() {
  return useQuery<ContaAzulStatus>({
    queryKey: [CONTA_AZUL_STATUS_KEY],
    queryFn: async () => (await api.get<ContaAzulStatus>('/api/v1/conta-azul/status')).data,
  });
}

/**
 * Inicia o OAuth: o backend gera a URL (com state) e o navegador vai para o login do CA.
 * Isto é navegação, não chamada de API — o front continua só falando com o FastAPI.
 */
export function useConectarContaAzul() {
  return useMutation<void, Error, void>({
    mutationFn: async () => {
      const { data } = await api.get<{ url: string }>('/api/v1/conta-azul/connect-url');
      window.location.href = data.url;
    },
  });
}

/** Apaga a credencial do ambiente atual no backend (bloqueado em produção). */
export function useDesconectarContaAzul() {
  const qc = useQueryClient();
  return useMutation<void, Error, void>({
    mutationFn: async () => { await api.post('/api/v1/conta-azul/disconnect'); },
    onSuccess: async () => {
      qc.invalidateQueries({ queryKey: [CONTA_AZUL_CONFIG_KEY] });
      await qc.invalidateQueries({ queryKey: [CONTA_AZUL_STATUS_KEY] });
    },
  });
}
