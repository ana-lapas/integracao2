import type { EskolareOrder, EskolarePayment } from '../types';

const VERDE = 'bg-emerald-100 text-emerald-700';
const CINZA = 'bg-slate-100 text-slate-600';

/** status_envio (envio ao Conta Azul) → rótulo pt-BR + classes do badge. */
const ENVIO_STATUS: Record<string, { label: string; classe: string }> = {
  PENDENTE_ENVIO:   { label: 'Pendente',        classe: CINZA },
  ENVIANDO:         { label: 'Enviando',        classe: 'bg-blue-100 text-blue-700' },
  ENVIADO:          { label: 'Enviado',         classe: VERDE },
  SINCRONIZADO:     { label: 'Enviado',         classe: VERDE },
  ERRO:             { label: 'Erro',            classe: 'bg-red-100 text-red-700' },
  VERIFICAR_MANUAL: { label: 'Verificar no CA', classe: 'bg-amber-100 text-amber-800' },
  IGNORADO:         { label: 'Ignorado',        classe: 'bg-slate-200 text-slate-500' },
};

export const envioStatus = (s: string | null) =>
  ENVIO_STATUS[s ?? 'PENDENTE_ENVIO'] ?? { label: s ?? '—', classe: CINZA };

const enviavel = (s: string | null) => !['ENVIADO', 'SINCRONIZADO', 'IGNORADO', 'VERIFICAR_MANUAL'].includes(s ?? '');
const ignoravel = (s: string | null) => ['PENDENTE_ENVIO', 'ERRO'].includes(s ?? '');

/** O que dá para fazer com uma linha. Os uids são sempre de PAGAMENTOS (é o que o backend recebe). */
export interface AcoesEnvio {
  enviar: string[]; ignorar: string[]; restaurar: string[];
  motivo: string | null;   // por que não dá para enviar
}

/** O backend confere tudo de novo e informa os pulados; aqui é só para orientar a tela. */
export function acoesDoPagamento(p: EskolarePayment): AcoesEnvio {
  const uid = [p.eskolare_uid];
  const motivo = p.status !== 'authorized' ? 'Pagamento não autorizado'
    : !p.order_uid ? 'Pedido ainda não sincronizado'
    : !enviavel(p.status_envio) ? envioStatus(p.status_envio).label : null;
  return {
    enviar: motivo ? [] : uid,
    ignorar: ignoravel(p.status_envio) ? uid : [],
    restaurar: p.status_envio === 'IGNORADO' ? uid : [],
    motivo,
  };
}

/** Um pedido age sobre todos os seus pagamentos autorizados. */
export function acoesDoPedido(o: EskolareOrder): AcoesEnvio {
  const pags = o.pagamentos_envio;
  const uids = (f: (s: string | null) => boolean) => pags.filter(p => f(p.status_envio)).map(p => p.uid);
  const pendentes = uids(enviavel);
  const motivo = !['invoiced', 'delivered'].includes(o.status) ? 'Pedido não faturado nem entregue'
    : !pags.length ? 'Sem pagamento autorizado: só vai no envio geral do Dashboard'
    : o.status_envio === 'VERIFICAR_MANUAL' ? 'Verificar no Conta Azul antes de reenviar'
    : !pendentes.length ? envioStatus(envioDoPedido(o)).label : null;
  const ignorados = uids(s => s === 'IGNORADO');
  return {
    enviar: motivo ? [] : pendentes,
    ignorar: uids(ignoravel),
    restaurar: ignorados.length === pags.length ? ignorados : [],
    motivo,
  };
}

/** Pedido com todos os pagamentos ignorados aparece como Ignorado. */
export const envioDoPedido = (o: EskolareOrder) =>
  o.pagamentos_envio.length && o.pagamentos_envio.every(p => p.status_envio === 'IGNORADO') ? 'IGNORADO' : o.status_envio;
