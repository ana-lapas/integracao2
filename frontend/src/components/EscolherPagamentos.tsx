import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { toast } from 'sonner';
import { api } from '../lib/api';
import { mensagemErro } from '../lib/apiError';
import { avisarEnvio, plural } from '../lib/envioResultado';
import { ui } from '../lib/estilos';
import { fmtBRL, fmtData, toNumber } from '../lib/orderStatus';
import { fmtParcelas } from '../lib/paymentStatus';
import { CONTA_AZUL_STATUS_KEY, useContaAzulStatus, useDestinoEnvio } from '../hooks/useContaAzulStatus';
import { useSyncStreamMutation } from '../hooks/useSyncStreamMutation';
import { useFecharPainel } from '../lib/painel';
import { BotaoEnviar } from './BotoesSync';
import { EsqueletoBloco } from './Esqueleto';
import { Botao, Chip, EnvioBadge, Painel, Progresso } from './ui';
import type { EscolhaPagamentos } from '../types';

/** Componente próprio: precisa estar dentro do <Painel> para fechar com a animação. */
function BotaoFechar({ disabled }: { disabled: boolean }) {
  return <Botao tom="discreto" onClick={useFecharPainel()} disabled={disabled}>Fechar</Botao>;
}

type Decisao = 'criar' | 'nao_criar';
const INVALIDATE = [CONTA_AZUL_STATUS_KEY, 'payments', 'orders', 'customers'];

/**
 * RN-13: pedido com mais de um pagamento autorizado. O usuário decide, por pagamento:
 * criar a entrada, não criar (ignorar) ou decidir depois (não marcar nada).
 * `orderUid`: mostra só esse pedido (aberto pela tela de Pedidos).
 */
export function EscolherPagamentos({ orderUid, onClose }: { orderUid?: string; onClose: () => void }) {
  const dryRun = useContaAzulStatus().data?.dry_run ?? false;
  const destino = useDestinoEnvio();
  const [decisoes, setDecisoes] = useState<Record<string, Decisao>>({});
  const envio = useSyncStreamMutation<{ payment_uids: string[] }>('/api/v1/conta-azul/sync/bulk', INVALIDATE);
  // Chave sob a do status: tudo que atualiza o status atualiza esta lista
  const lista = useQuery({
    queryKey: [CONTA_AZUL_STATUS_KEY, 'escolhas'],
    queryFn: async () => (await api.get<EscolhaPagamentos[]>('/api/v1/conta-azul/escolhas')).data,
  });
  const pedidos = (lista.data ?? []).filter(p => !orderUid || p.eskolare_uid === orderUid);
  const abertos = pedidos.flatMap(p => p.pagamentos).filter(p => p.status_envio !== 'ENVIADO');
  const com = (d: Decisao) => abertos.filter(p => decisoes[p.uid] === d).map(p => p.uid);
  const criar = com('criar'), naoCriar = com('nao_criar');

  const decidir = (uids: string[], d: Decisao) => setDecisoes(m => {
    const desligar = uids.every(u => m[u] === d);   // clicar de novo = decidir depois
    const novo = { ...m };
    uids.forEach(u => { if (desligar) delete novo[u]; else novo[u] = d; });
    return novo;
  });

  const aplicar = useMutation<void, Error, void>({
    mutationFn: async () => {
      // Ignora antes de enviar: as duas ações usam o mesmo lock no backend
      for (const uid of naoCriar) await api.post(`/api/v1/conta-azul/payments/${uid}/ignorar`);
      if (criar.length) {
        const d = await envio.mutation.mutateAsync({ payment_uids: criar });
        avisarEnvio(d, plural(criar.length, 'pagamento', 'pagamentos'), criar.length > 1);
      }
      if (naoCriar.length) toast.success(`${plural(naoCriar.length, 'pagamento não será criado', 'pagamentos não serão criados')}. Dá para restaurar em Pagamentos.`);
    },
    onSuccess: () => setDecisoes({}),
    onError: (e) => toast.error(mensagemErro(e)),
    // Mesmo com erro no meio, parte das decisões pode ter sido gravada
    onSettled: () => lista.refetch(),
  });

  const confirmar = () => {
    const partes = [
      criar.length && `${dryRun ? 'Simular a criação de' : 'Criar'} ${plural(criar.length, 'pagamento', 'pagamentos')} em ${destino}, em aberto`,
      naoCriar.length && `Não criar ${plural(naoCriar.length, 'pagamento', 'pagamentos')} (ficam como ignorados)`,
    ].filter(Boolean);
    if (window.confirm(`${partes.join('\n')}\n\nConfirmar?`)) aplicar.mutate();
  };

  return (
    <Painel titulo="Escolher pagamentos" rotulo="Escolher pagamentos" onClose={onClose}>
      <p className={ui.texto}>
        Estes pedidos têm mais de um pagamento autorizado. Escolha quais viram entrada no Conta Azul. O que não for marcado continua esperando.
      </p>
      {lista.isLoading && <EsqueletoBloco rotulo="Buscando pedidos com mais de um pagamento…" linhas={6} />}
      {lista.isError && <p className={ui.erro}>{mensagemErro(lista.error)}</p>}
      {lista.data && pedidos.length === 0 && <p className="text-sm text-slate-500">Nenhum pedido esperando escolha.</p>}

      {pedidos.map(p => {
        const pendentes = p.pagamentos.filter(x => x.status_envio !== 'ENVIADO').map(x => x.uid);
        const soma = p.pagamentos.filter(x => x.status_envio === 'ENVIADO' || decisoes[x.uid] === 'criar')
          .reduce((t, x) => t + (toNumber(x.amount) ?? 0), 0);
        return (
          <section key={p.eskolare_uid} aria-label={`Pedido ${p.order_number}`} className="mb-4 rounded-xl bg-slate-50 p-4">
            <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
              <div>
                <strong className="font-medium">{p.customer_name ?? '—'}</strong>
                <div className="text-xs text-slate-500">Pedido {p.order_number} · total {fmtBRL(p.total)}</div>
              </div>
              {pendentes.length > 1 && (
                <Botao className="h-8! px-3! text-xs!" disabled={aplicar.isPending} onClick={() => decidir(pendentes, 'criar')}>
                  {pendentes.length === 2 ? 'Criar os dois' : 'Criar todos'}
                </Botao>
              )}
            </div>
            {p.pagamentos.map(x => (
              <div key={x.uid} className="mb-2 flex flex-wrap items-center justify-between gap-2 rounded-xl bg-white px-3 py-2.5 shadow-sm">
                <div className="text-sm tabular-nums">
                  <span className="font-medium">{fmtBRL(x.amount)}</span> · {x.forma ?? '—'} · {fmtParcelas(x.installments, x.installment_amount)}
                  <div className="text-xs text-slate-500">{x.code} · pago em {fmtData(x.date_paid)}</div>
                  {x.mensagem_erro && <div className="text-xs text-red-700">{x.mensagem_erro}</div>}
                </div>
                {x.status_envio === 'ENVIADO' ? <EnvioBadge status="ENVIADO" /> : (
                  <fieldset disabled={aplicar.isPending} aria-label={`Decisão para ${x.code}`} className="m-0 flex gap-1.5 border-0 p-0">
                    <Chip ativo={decisoes[x.uid] === 'criar'} onClick={() => decidir([x.uid], 'criar')}>Criar</Chip>
                    <Chip ativo={decisoes[x.uid] === 'nao_criar'} onClick={() => decidir([x.uid], 'nao_criar')}>Não criar</Chip>
                  </fieldset>
                )}
              </div>
            ))}
            <div className="text-xs text-slate-500">No Conta Azul ficará: <strong>{fmtBRL(soma)}</strong> de {fmtBRL(p.total)}</div>
          </section>
        );
      })}

      <div className="sticky -bottom-6 -mx-6 -mb-6 bg-white px-6 py-4 shadow-[0_-4px_12px_rgba(0,0,0,.06)]">
        {envio.mutation.isPending && <Progresso progress={envio.progress} rotulo={dryRun ? 'Simulando o envio…' : 'Criando entradas no Conta Azul…'} />}
        <div className="flex items-center justify-end gap-2">
          <BotaoFechar disabled={aplicar.isPending} />
          <BotaoEnviar dryRun={dryRun} pendente={aplicar.isPending} disabled={!criar.length && !naoCriar.length} onClick={confirmar}>
            {criar.length || !naoCriar.length ? 'Enviar para Conta Azul' : 'Salvar escolha'}
          </BotaoEnviar>
        </div>
      </div>
    </Painel>
  );
}
