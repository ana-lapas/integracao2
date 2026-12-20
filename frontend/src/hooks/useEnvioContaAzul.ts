import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { api } from '../lib/api';
import { mensagemErro } from '../lib/apiError';
import { avisarEnvio, plural } from '../lib/envioResultado';
import type { LinhaEnvio } from '../lib/envioStatus';
import { useSyncStreamMutation } from './useSyncStreamMutation';
import { CONTA_AZUL_STATUS_KEY, useContaAzulStatus, useDestinoEnvio } from './useContaAzulStatus';
import { CONCILIACAO_KEY } from './useConciliacao';

const INVALIDATE = ['payments', 'orders', 'customers', CONTA_AZUL_STATUS_KEY, CONCILIACAO_KEY];
const MAX_ENVIO = 500;   // limite do endpoint /sync/bulk

/** Seleção, envio (RN-02: só cria entradas em aberto) e ignorar/restaurar (RN-09), iguais em Pedidos e Pagamentos. `unidade`: ['pagamento', 'pagamentos']. */
export function useEnvioContaAzul([um, varios]: readonly [string, string]) {
  const qc = useQueryClient();
  const status = useContaAzulStatus();
  const destino = useDestinoEnvio();
  const { mutation: envio, progress } = useSyncStreamMutation<{ payment_uids: string[]; order_uids: string[] }>('/api/v1/conta-azul/sync/bulk', INVALIDATE);
  const [marcados, setMarcados] = useState<ReadonlyMap<string, LinhaEnvio>>(new Map());   // mantidos ao trocar de página
  const dryRun = status.data?.dry_run ?? false;

  const marcar = (linhas: LinhaEnvio[], ligar: boolean) => setMarcados(m => {
    const novo = new Map(m);
    linhas.forEach(l => (ligar ? novo.set(l.id, l) : novo.delete(l.id)));
    return novo;
  });
  const limpar = () => setMarcados(new Map());

  const enviar = (linhas: LinhaEnvio[]) => {
    const uids = linhas.flatMap(l => l.uids);
    if (uids.length > MAX_ENVIO) { toast.error(`Selecione no máximo ${MAX_ENVIO} pagamentos por envio.`); return; }
    const alvo = plural(linhas.length, um, varios);
    if (!window.confirm(dryRun ? `Simular o envio de ${alvo}? Nada será gravado no Conta Azul.` : `Enviar ${alvo} para ${destino}?\n\nAs entradas são criadas em aberto. A baixa entra sozinha quando a Eskolare sacar cada parcela.`)) return;
    envio.mutate({ payment_uids: uids, order_uids: linhas.flatMap(l => l.pedidos ?? []) }, {
      onSuccess: (d) => { marcar(linhas, false); avisarEnvio(d, alvo, linhas.length > 1); },
      onError: (e) => toast.error(`Falha no envio: ${e.message}`),
    });
  };

  const alterar = useMutation<void, Error, { linha: LinhaEnvio; acao: 'ignorar' | 'restaurar' }>({
    mutationFn: async ({ linha, acao }) => {   // em sequência: cada chamada usa o mesmo lock no backend
      for (const uid of linha.uids) await api.post(`/api/v1/conta-azul/payments/${uid}/${acao}`);
    },
    onSuccess: (_, { linha, acao }) => {
      marcar([linha], false);
      toast.success(`1 ${um} ${acao === 'ignorar' ? 'ignorado' : 'restaurado'}.`);
    },
    onError: (e) => toast.error(mensagemErro(e)),
    onSettled: () => Promise.all(INVALIDATE.map(k => qc.invalidateQueries({ queryKey: [k] }))),
  });

  const ignorar = (linha: LinhaEnvio, nome: string) => {
    if (window.confirm(`Ignorar o ${um} ${nome}? Ele não será enviado ao Conta Azul. Dá para restaurar depois.`)) {
      alterar.mutate({ linha, acao: 'ignorar' });
    }
  };

  return {
    marcados, marcar, limpar, enviar, ignorar, envio, progress, dryRun,
    restaurar: (linha: LinhaEnvio) => alterar.mutate({ linha, acao: 'restaurar' }),
    unidade: [um, varios] as const,
    ocupado: envio.isPending || alterar.isPending || !status.data,
  };
}

export type EnvioContaAzul = ReturnType<typeof useEnvioContaAzul>;
