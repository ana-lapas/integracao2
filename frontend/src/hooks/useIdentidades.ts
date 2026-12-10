import { useMutation, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { api } from '../lib/api';
import { mensagemErro } from '../lib/apiError';
import { plural } from '../lib/envioResultado';
import type { IdentidadeIn, NomePadrao } from '../types';
import { CONTA_AZUL_STATUS_KEY } from './useContaAzulStatus';

export const IDENTIDADES_KEY = 'identidades';
const URL = '/api/v1/identidades';

/** Escritas das identidades: toast + refaz as telas que dependem delas. */
function useAcao<T>(fn: (v: T) => Promise<unknown>, sucesso: (v: T) => string) {
  const qc = useQueryClient();
  return useMutation<unknown, Error, T>({
    mutationFn: fn,
    onSuccess: (_, v) => {
      toast.success(sucesso(v));
      return Promise.all([IDENTIDADES_KEY, 'customers', CONTA_AZUL_STATUS_KEY].map(k => qc.invalidateQueries({ queryKey: [k] })));
    },
    onError: (e) => toast.error(mensagemErro(e)),
  });
}

export const useConfirmarIdentidades = () => useAcao<IdentidadeIn[]>(
  (itens) => api.post(URL, { itens }),
  (itens) => plural(itens.length, 'identidade confirmada.', 'identidades confirmadas.'));

export const useDesfazerIdentidade = () => useAcao<string>((id) => api.delete(`${URL}/${id}`), () => 'Identidade desfeita.');

export const useNomePadrao = () => useAcao<NomePadrao>(
  (nome_padrao) => api.put(`${URL}/nome-padrao`, { nome_padrao }),
  (v) => `Nome padrão: ${v === 'sophia' ? 'Sophia' : 'Eskolare'}. Vale para as pendentes.`);
