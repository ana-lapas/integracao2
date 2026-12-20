import { useCallback, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { api } from '../lib/api';
import { mensagemErro } from '../lib/apiError';
import { avisarEnvio, plural } from '../lib/envioResultado';
import { chaveParcela, CONCILIACAO_KEY } from './useConciliacao';
import { CONTA_AZUL_STATUS_KEY, useContaAzulStatus, useDestinoEnvio } from './useContaAzulStatus';
import { useSyncStreamMutation } from './useSyncStreamMutation';
import type { JobBaixa, PagamentoConciliacao, ParcelaConciliacao, ResultadoAcaoCa } from '../types';

const BASE = '/api/v1/conciliacao-eskolare';
const INVALIDATE = [CONCILIACAO_KEY, 'payments', 'orders', CONTA_AZUL_STATUS_KEY];
const POLL_MS = 1_000;
const POLL_MAX = 60;   // 60 s; depois disso o worker continua sozinho

/** Pedido de confirmação aberto no modal (ConfirmarAcao). */
export type PedidoAcao =
  | { tipo: 'enviar'; pg: PagamentoConciliacao }
  | { tipo: 'baixar'; pg: PagamentoConciliacao; p: ParcelaConciliacao }
  | { tipo: 'recriar'; pg: PagamentoConciliacao };

const espera = (ms: number) => new Promise(r => setTimeout(r, ms));

/**
 * Ações da coluna Conta Azul da conciliação.
 * Enviar = o envio de sempre (/conta-azul/sync/bulk, 1 entrada com N parcelas por pagamento).
 * Dar baixa / Reenviar = job do outbox de baixas, acompanhado a cada 1 s (RN-16).
 */
export function useAcoesConciliacao() {
  const qc = useQueryClient();
  const dryRun = useContaAzulStatus().data?.dry_run ?? false;
  const destino = useDestinoEnvio();
  const { mutation: envio, progress } = useSyncStreamMutation<{ payment_uids: string[]; order_uids: string[] }>('/api/v1/conta-azul/sync/bulk', INVALIDATE);
  const [pedido, setPedido] = useState<PedidoAcao | null>(null);
  const [ocupadas, setOcupadas] = useState<ReadonlySet<string>>(new Set());   // parcelas com ação em andamento

  const marcar = useCallback((chave: string, ligar: boolean) => setOcupadas(s => {
    const n = new Set(s);
    if (ligar) n.add(chave); else n.delete(chave);
    return n;
  }), []);
  const atualizar = useCallback(() => Promise.all(INVALIDATE.map(k => qc.invalidateQueries({ queryKey: [k] }))), [qc]);

  /** Acompanha o job até DONE/FAILED; a linha muda sozinha (invalidate) sem recarregar a página. */
  const acompanhar = useCallback(async (jobId: number, rotulo: string) => {
    await atualizar();   // mostra "Enviando" já
    for (let i = 0; i < POLL_MAX; i++) {
      await espera(POLL_MS);
      let job: JobBaixa;
      try { job = (await api.get<JobBaixa>(`${BASE}/jobs/${jobId}`)).data; } catch { continue; }
      if (!job.concluido) continue;
      if (job.status === 'DONE') toast.success(`Baixa da ${rotulo} registrada no Conta Azul.`);
      else toast.error(`Baixa da ${rotulo} falhou: ${job.ultimo_erro ?? job.mensagem_erro ?? 'erro desconhecido'}`);
      return;
    }
    toast.info(`A baixa da ${rotulo} continua na fila. A tela atualiza quando terminar.`);
  }, [atualizar]);

  /** Resposta comum de baixar/reenviar. */
  const tratar = useCallback(async (r: ResultadoAcaoCa, pg: PagamentoConciliacao, rotulo: string) => {
    if (r.resultado === 'na_fila' && r.job_id) { toast.info(`Baixa da ${rotulo} na fila…`); await acompanhar(r.job_id, rotulo); }
    else if (r.resultado === 'ja_feito') toast.success(`A ${rotulo} já tinha baixa no Conta Azul.`);
    else if (r.resultado === 'enviar') setPedido({ tipo: 'enviar', pg });          // a entrada nem foi criada
    else if (r.resultado === 'entrada_apagada') setPedido({ tipo: 'recriar', pg }); // RN-17
  }, [acompanhar]);

  const postar = useCallback(async (p: ParcelaConciliacao, pg: PagamentoConciliacao, acao: 'baixar' | 'reenviar') => {
    const chave = chaveParcela(p.batch_uid, p.installment), rotulo = `parcela ${p.installment} de ${pg.code ?? ''}`.trim();
    marcar(chave, true);
    try {
      const r = (await api.post<ResultadoAcaoCa>(`${BASE}/parcelas/${p.batch_uid}/${p.installment}/${acao}`)).data;
      await tratar(r, pg, rotulo);
    } catch (e) {
      toast.error(mensagemErro(e));
    } finally {
      marcar(chave, false);
      await atualizar();
    }
  }, [marcar, tratar, atualizar]);

  /** Botão da linha. Enviar e Dar baixa pedem confirmação; Reenviar primeiro descobre o que fazer. */
  const acionar = useCallback((p: ParcelaConciliacao, pg: PagamentoConciliacao) => {
    if (p.ca_acao === 'enviar') setPedido({ tipo: 'enviar', pg });
    else if (p.ca_acao === 'baixar') setPedido({ tipo: 'baixar', pg, p });
    else if (p.ca_acao === 'reenviar') void postar(p, pg, 'reenviar');
  }, [postar]);

  const enviarPedido = useCallback((pg: PagamentoConciliacao) => setPedido({ tipo: 'enviar', pg }), []);

  const enviar = (pg: PagamentoConciliacao) => envio.mutate({ payment_uids: [pg.payment_uid], order_uids: [] }, {
    onSuccess: d => avisarEnvio(d, `Pagamento ${pg.code ?? ''}`.trim(), false),
    onError: e => toast.error(`Falha no envio: ${e.message}`),
  });

  /** "Confirmar" do modal. */
  const confirmar = async () => {
    const atual = pedido;
    setPedido(null);
    if (!atual) return;
    if (atual.tipo === 'enviar') enviar(atual.pg);
    else if (atual.tipo === 'baixar') await postar(atual.p, atual.pg, 'baixar');
    else {
      try {
        const r = (await api.post<ResultadoAcaoCa>(`${BASE}/pagamentos/${encodeURIComponent(atual.pg.code ?? '')}/recriar`)).data;
        toast.info(`Entrada antiga esquecida (${plural(r.parcelas ?? 0, 'parcela apagada', 'parcelas apagadas')}). Criando a nova…`);
        enviar(atual.pg);   // o usuário já confirmou a criação da entrada nova neste modal
      } catch (e) {
        toast.error(mensagemErro(e));
        await atualizar();
      }
    }
  };

  return {
    pedido, confirmar, cancelar: () => setPedido(null), acionar, enviarPedido,
    ocupadas, enviando: envio.isPending, progress, dryRun, destino,
  };
}
