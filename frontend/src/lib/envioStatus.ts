import type { EskolareOrder, EskolarePayment } from '../types';
import type { Tom } from './tons';

// Regras de negócio (RN-xx): backend/app/services/conta_azul/__init__.py

/** status_envio → rótulo pt-BR + tom do badge. RN-02: "Enviado" = entrada criada em aberto, não "recebido". */
const ENVIO_STATUS: Record<string, { label: string; tom: Tom }> = {
  PENDENTE_ENVIO:   { label: 'Pendente',        tom: 'cinza' },
  ENVIANDO:         { label: 'Enviando',        tom: 'azul' },
  ENVIADO:          { label: 'Enviado',         tom: 'verde' },
  SINCRONIZADO:     { label: 'Enviado',         tom: 'verde' },
  ERRO:             { label: 'Erro',            tom: 'vermelho' },
  VERIFICAR_MANUAL: { label: 'Verificar no CA', tom: 'ambar' },
  IGNORADO:         { label: 'Ignorado',        tom: 'cinza' },
};

export const envioStatus = (s: string | null) =>
  ENVIO_STATUS[s ?? 'PENDENTE_ENVIO'] ?? { label: s ?? '—', tom: 'cinza' as const };

const enviavel = (s: string | null) => !['ENVIADO', 'SINCRONIZADO', 'IGNORADO', 'VERIFICAR_MANUAL'].includes(s ?? '');
/** RN-09: só antes de existir entrada no Conta Azul. */
const ignoravel = (s: string | null) => ['PENDENTE_ENVIO', 'ERRO'].includes(s ?? '');

/** Linha da tabela e o que ela envia: pagamentos ou, sem pagamento autorizado, o próprio pedido. */
export interface LinhaEnvio { id: string; uids: string[]; pedidos?: string[]; }

/** O que dá para fazer com uma linha. `ignorar`/`restaurar` são uids de pagamentos. */
export interface AcoesEnvio {
  enviar: LinhaEnvio | null; ignorar: string[]; restaurar: string[];
  motivo: string | null;   // por que não dá para enviar
  escolher?: boolean;      // RN-13: vários pagamentos, abrir a escolha em vez de enviar direto
}

/** O backend confere tudo de novo e informa os pulados; aqui é só para orientar a tela. */
export function acoesDoPagamento(p: EskolarePayment): AcoesEnvio {
  const uid = [p.eskolare_uid];
  const motivo = p.status !== 'authorized' ? 'Pagamento não autorizado'
    : !p.order_uid ? 'Pedido ainda não sincronizado'
    : !enviavel(p.status_envio) ? envioStatus(p.status_envio).label : null;
  return {
    enviar: motivo ? null : { id: p.eskolare_uid, uids: uid },
    ignorar: ignoravel(p.status_envio) ? uid : [],
    restaurar: p.status_envio === 'IGNORADO' ? uid : [],
    motivo,
  };
}

/** RN-03: um pedido age sobre todos os seus pagamentos autorizados. RN-04: sem nenhum, envia o próprio pedido (entrada com o total). */
export function acoesDoPedido(o: EskolareOrder): AcoesEnvio {
  const pags = o.pagamentos_envio;
  const uids = (f: (s: string | null) => boolean) => pags.filter(p => f(p.status_envio)).map(p => p.uid);
  const pendentes = uids(enviavel);
  // RN-01: só faturado ou entregue
  const motivo = !['invoiced', 'delivered'].includes(o.status) ? 'Pedido não faturado nem entregue'
    : o.status_envio === 'VERIFICAR_MANUAL' ? 'Verificar no Conta Azul antes de reenviar'
    : !(pags.length ? pendentes.length : enviavel(o.status_envio)) ? envioStatus(envioDoPedido(o)).label : null;
  const ignorados = uids(s => s === 'IGNORADO');
  // RN-13: fora do lote; o ícone Enviar abre a escolha
  const escolher = !motivo && pags.length - ignorados.length > 1;
  return {
    enviar: motivo || escolher ? null : { id: o.eskolare_uid, uids: pendentes, pedidos: pags.length ? [] : [o.eskolare_uid] },
    ignorar: uids(ignoravel),
    restaurar: ignorados.length === pags.length ? ignorados : [],   // sem pagamentos: [] nos dois casos
    motivo: escolher ? 'mais de um pagamento: escolha qual criar' : motivo,
    escolher,
  };
}

/** RN-09: pedido com todos os pagamentos ignorados aparece como Ignorado. */
export const envioDoPedido = (o: EskolareOrder) =>
  o.pagamentos_envio.length && o.pagamentos_envio.every(p => p.status_envio === 'IGNORADO') ? 'IGNORADO' : o.status_envio;
