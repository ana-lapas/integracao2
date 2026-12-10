import { toast } from 'sonner';
import type { SyncStreamDone } from '../types';

export const plural = (n: number, um: string, varios: string) => `${n} ${n === 1 ? um : varios}`;

/** Toast do fim de um envio. `alvo` = "3 pagamentos". Só é "sucesso" se nada falhou nem ficou de fora. */
export function avisarEnvio(d: SyncStreamDone, alvo: string, plural_: boolean) {
  const problemas = [
    d.erros && plural(d.erros, 'erro', 'erros'),
    d.verificar_manual && `${d.verificar_manual} para verificar no Conta Azul`,
    !d.pulados?.length && d.aguardando_identidade && `${plural(d.aguardando_identidade, 'pedido aguardando', 'pedidos aguardando')} identidade`,
    d.pulados?.length && plural(d.pulados.length, 'pagamento não enviado', 'pagamentos não enviados'),
  ].filter(Boolean).join(', ');
  if (problemas) toast.warning(`${d.dry_run ? 'Simulação' : 'Envio'} com pendências: ${problemas}.`);
  else if (d.dry_run) toast.success(`Simulação concluída: ${alvo}. Nada foi enviado.`);
  else toast.success(`${alvo} ${plural_ ? 'enviados' : 'enviado'} com sucesso!`);
}
