import type { EskolarePayment, SyncStatus } from '../types';

/** status_envio (envio ao Conta Azul) → rótulo pt-BR + classes do badge. */
const ENVIO_STATUS: Record<SyncStatus, { label: string; classe: string }> = {
  PENDENTE_ENVIO:   { label: 'Pendente',         classe: 'bg-slate-100 text-slate-600' },
  ENVIANDO:         { label: 'Enviando',         classe: 'bg-blue-100 text-blue-800' },
  ENVIADO:          { label: 'Enviado',          classe: 'bg-green-100 text-green-800' },
  ERRO:             { label: 'Erro',             classe: 'bg-red-100 text-red-800' },
  VERIFICAR_MANUAL: { label: 'Verificar no CA',  classe: 'bg-amber-100 text-amber-800' },
  IGNORADO:         { label: 'Ignorado',         classe: 'bg-slate-200 text-slate-500' },
};

export const envioStatus = (s: SyncStatus | null) => ENVIO_STATUS[s ?? 'PENDENTE_ENVIO'];

/** Pode ser escolhido para envio. O backend confere de novo e informa os pulados. */
export const podeEnviar = (p: EskolarePayment) =>
  p.status === 'authorized' && !!p.order_uid && !['ENVIADO', 'IGNORADO', 'VERIFICAR_MANUAL'].includes(p.status_envio ?? '');

/** Só antes de existir receita no Conta Azul. */
export const podeIgnorar = (p: EskolarePayment) => ['PENDENTE_ENVIO', 'ERRO'].includes(p.status_envio ?? '');
