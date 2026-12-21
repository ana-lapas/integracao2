import { toast } from 'sonner';
import type { SyncStreamDone } from '../types';

const MAX_MOTIVOS = 3;   // até 3 pulados, o toast diz qual e por quê

export const plural = (n: number, um: string, varios: string) => `${n} ${n === 1 ? um : varios}`;

/** Toast do fim de um envio. `alvo` = "3 pagamentos". Só é "sucesso" se nada falhou nem ficou de fora. */
export function avisarEnvio(d: SyncStreamDone, alvo: string, varios: boolean, feminino = false) {
  const enviado = `enviad${feminino ? 'a' : 'o'}${varios ? 's' : ''}`;
  const problemas = [
    d.erros && plural(d.erros, 'erro', 'erros'),
    d.verificar_manual && `${d.verificar_manual} para verificar no Conta Azul`,
    !d.pulados?.length && d.aguardando_identidade && `${plural(d.aguardando_identidade, 'pedido aguardando', 'pedidos aguardando')} identidade (confirme a pessoa em Identidades)`,
    d.aguardando_escolha && `${plural(d.aguardando_escolha, 'pedido aguardando', 'pedidos aguardando')} escolha do pagamento`,
    d.pulados?.length && (d.pulados.length <= MAX_MOTIVOS
      ? `não enviado: ${d.pulados.map(p => `${p.code} (${p.motivo})`).join('; ')}`
      : plural(d.pulados.length, 'pagamento não enviado', 'pagamentos não enviados')),
  ].filter(Boolean).join(', ');
  if (problemas) toast.warning(`${d.dry_run ? 'Simulação' : 'Envio'} com pendências: ${problemas}.`);
  else if (d.dry_run) toast.success(`Simulação concluída: ${alvo}. Nada foi enviado.`);
  else toast.success(`${alvo} ${enviado} com sucesso!`);
}
