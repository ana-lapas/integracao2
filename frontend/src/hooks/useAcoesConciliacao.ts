import { useCallback, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { api } from '../lib/api';
import { mensagemErro } from '../lib/apiError';
import { ESTADO, type GrupoParcelas } from '../lib/conciliacao';
import { avisarEnvio, plural } from '../lib/envioResultado';
import { chaveParcela, CONCILIACAO_KEY } from './useConciliacao';
import { CONTA_AZUL_STATUS_KEY, useContaAzulStatus, useDestinoEnvio } from './useContaAzulStatus';
import { useSyncStreamMutation } from './useSyncStreamMutation';
import type { JobBaixa, PagamentoConciliacao, ParcelaConciliacao, ResultadoAcaoCa } from '../types';

const BASE = '/api/v1/conciliacao-eskolare';
const INVALIDATE = [CONCILIACAO_KEY, 'payments', 'orders', CONTA_AZUL_STATUS_KEY];
const POLL_MS = 1_000;
const POLL_MAX = 60;   // 60 s; depois disso o worker continua sozinho

/** Pedido de confirmação aberto no modal (ConfirmarAcao). `baixar` vale para as parcelas de um grupo. */
export type PedidoAcao =
  | { tipo: 'enviar'; pg: PagamentoConciliacao }
  | { tipo: 'baixar'; pg: PagamentoConciliacao; parcelas: ParcelaConciliacao[] }
  | { tipo: 'recriar'; pg: PagamentoConciliacao };

const espera = (ms: number) => new Promise(r => setTimeout(r, ms));

/**
 * Ações da coluna "Situação / Próximo passo" (no máximo 1 por grupo de parcelas).
 * Criar entrada = o envio de sempre (/conta-azul/sync/bulk, 1 entrada com N parcelas por pagamento).
 * Dar baixa / Reenviar = 1 job do outbox por parcela (endpoints atuais), acompanhados juntos a cada 1 s (RN-16).
 */
export function useAcoesConciliacao() {
  const qc = useQueryClient();
  const dryRun = useContaAzulStatus().data?.dry_run ?? false;
  const destino = useDestinoEnvio();
  const { mutation: envio, progress } = useSyncStreamMutation<{ payment_uids: string[]; order_uids: string[] }>('/api/v1/conta-azul/sync/bulk', INVALIDATE);
  const [pedido, setPedido] = useState<PedidoAcao | null>(null);
  const [ocupadas, setOcupadas] = useState<ReadonlySet<string>>(new Set());   // parcelas com ação em andamento

  const marcar = useCallback((chaves: string[], ligar: boolean) => setOcupadas(s => {
    const n = new Set(s);
    chaves.forEach(c => (ligar ? n.add(c) : n.delete(c)));
    return n;
  }), []);
  const atualizar = useCallback(() => Promise.all(INVALIDATE.map(k => qc.invalidateQueries({ queryKey: [k] }))), [qc]);

  /** Acompanha os jobs até todos terminarem (DONE/FAILED) e avisa uma vez só, com o resumo. */
  const acompanhar = useCallback(async (jobs: number[], rotulo: string) => {
    await atualizar();   // mostra "Processando" já
    const pendentes = new Set(jobs);
    const falhas: string[] = [];
    let feitas = 0;
    for (let i = 0; i < POLL_MAX && pendentes.size; i++) {
      await espera(POLL_MS);
      for (const id of [...pendentes]) {
        let job: JobBaixa;
        try { job = (await api.get<JobBaixa>(`${BASE}/jobs/${id}`)).data; } catch { continue; }
        if (!job.concluido) continue;
        pendentes.delete(id);
        if (job.status === 'DONE') feitas++;
        else falhas.push(job.ultimo_erro ?? job.mensagem_erro ?? 'erro desconhecido');
      }
    }
    if (feitas) toast.success(`${plural(feitas, 'baixa registrada', 'baixas registradas')} no Conta Azul (${rotulo}).`);
    if (falhas.length) toast.error(`${plural(falhas.length, 'baixa falhou', 'baixas falharam')} (${rotulo}): ${falhas[0]}`);
    if (pendentes.size) toast.info(`${plural(pendentes.size, 'baixa continua', 'baixas continuam')} na fila. A tela atualiza quando terminar.`);
  }, [atualizar]);

  /** Baixar ou reenviar várias parcelas: 1 POST por parcela (endpoints atuais), depois acompanha os jobs juntos. */
  const postarVarias = useCallback(async (parcelas: ParcelaConciliacao[], pg: PagamentoConciliacao, acao: 'baixar' | 'reenviar') => {
    const chaves = parcelas.map(p => chaveParcela(p.batch_uid, p.installment));
    const rotulo = `${pg.code ?? ''} ${plural(parcelas.length, 'parcela', 'parcelas')}`.trim();
    marcar(chaves, true);
    try {
      const jobs: number[] = [];
      let jaFeitas = 0;
      for (const p of parcelas) {   // em sequência: cada POST confere o estado no servidor antes de agir
        const r = (await api.post<ResultadoAcaoCa>(`${BASE}/parcelas/${p.batch_uid}/${p.installment}/${acao}`)).data;
        if (r.resultado === 'na_fila' && r.job_id) jobs.push(r.job_id);
        else if (r.resultado === 'ja_feito') jaFeitas++;
        else if (r.resultado === 'enviar') { setPedido({ tipo: 'enviar', pg }); return; }         // a entrada nem foi criada
        else if (r.resultado === 'entrada_apagada') { setPedido({ tipo: 'recriar', pg }); return; } // RN-17
      }
      if (jaFeitas) toast.success(`${plural(jaFeitas, 'parcela já tinha', 'parcelas já tinham')} baixa no Conta Azul.`);
      if (jobs.length) {
        toast.info(`${plural(jobs.length, 'baixa', 'baixas')} na fila (${rotulo})…`);
        await acompanhar(jobs, rotulo);
      }
    } catch (e) {
      toast.error(mensagemErro(e));
    } finally {
      marcar(chaves, false);
      await atualizar();
    }
  }, [marcar, acompanhar, atualizar]);

  /** O botão da linha de grupo. Criar entrada, Dar baixa e Recriar pedem confirmação; Reenviar descobre o que fazer. */
  const acionarGrupo = useCallback((grupo: GrupoParcelas, pg: PagamentoConciliacao) => {
    const acao = ESTADO[grupo.estado].acao;
    if (acao === 'enviar') setPedido({ tipo: 'enviar', pg });
    else if (acao === 'baixar') setPedido({ tipo: 'baixar', pg, parcelas: grupo.parcelas });
    else if (acao === 'recriar') setPedido({ tipo: 'recriar', pg });
    else if (acao === 'reenviar') void postarVarias(grupo.parcelas, pg, 'reenviar');
  }, [postarVarias]);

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
    else if (atual.tipo === 'baixar') await postarVarias(atual.parcelas, atual.pg, 'baixar');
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
    pedido, confirmar, cancelar: () => setPedido(null), acionarGrupo, enviarPedido,
    ocupadas, enviando: envio.isPending, progress, dryRun, destino,
  };
}
