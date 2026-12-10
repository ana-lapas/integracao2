import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useEskolareSyncStream } from './useSkolareSyncStream';
import type { SyncProgress, SyncStreamDone } from '../types';

/**
 * Sync via SSE exposto como mutation do TanStack + progresso.
 *
 * DRY: usado pelos botões de components/BotoesSync.tsx e pelo envio em massa.
 * Operação longa disparada pela UI deve SEMPRE ir por aqui (stream com
 * progresso), nunca pelo endpoint bloqueante — esse fica para cron/CLI.
 *
 * @param endpoint  Ex: '/api/v1/eskolare/sync/customers/stream'
 * @param queriesToInvalidate  Queries refeitas ao concluir (ex: ['customers'])
 * TBody: corpo JSON do POST, passado em `mutate(body)`. Padrão: sem corpo.
 */
export function useSyncStreamMutation<TBody = void>(endpoint: string, queriesToInvalidate: string[]) {
  const qc = useQueryClient();
  const [progress, setProgress] = useState<SyncProgress | null>(null);
  const stream = useEskolareSyncStream(endpoint, setProgress);

  const mutation = useMutation<SyncStreamDone, Error, TBody>({
    mutationFn: (body) => { setProgress(null); return stream.start(body); },
    // também em erro: um sync interrompido pode ter processado parte dos itens
    onSettled: () => queriesToInvalidate.forEach(q => qc.invalidateQueries({ queryKey: [q] })),
  });

  return { mutation, progress, cancel: stream.cancel };
}
