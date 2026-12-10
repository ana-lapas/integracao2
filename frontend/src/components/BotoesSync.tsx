import type { ButtonHTMLAttributes } from 'react';
import type { UseMutationResult } from '@tanstack/react-query';
import { Download, LoaderCircle, Upload } from 'lucide-react';
import { toast } from 'sonner';
import { Botao, Progresso } from './ui';
import { mensagemErro } from '../lib/apiError';
import type { SyncProgress } from '../types';

type Props = ButtonHTMLAttributes<HTMLButtonElement> & { pendente?: boolean; fazendo?: string };

const girando = <LoaderCircle size={16} className="animate-spin" aria-hidden />;

/** PADRÃO: todo botão que traz dados para o banco (⬇️, azul). */
export function BotaoBaixar({ pendente, fazendo = 'Sincronizando…', disabled, children = 'Sincronizar Eskolare', ...props }: Props) {
  return (
    <Botao tom="azul" icone={pendente ? undefined : Download} disabled={disabled || pendente} {...props}>
      {pendente ? <>{girando}{fazendo}</> : children}
    </Botao>
  );
}

/** PADRÃO: todo botão que envia ao financeiro (⬆️, verde). O ambiente e a simulação ficam no topo da página. */
export function BotaoEnviar({ pendente, fazendo = 'Criando entradas no Conta Azul…', disabled, dryRun, children = 'Enviar para Conta Azul', ...props }: Props & { dryRun: boolean }) {
  return (
    <Botao tom="verde" icone={pendente ? undefined : Upload} disabled={disabled || pendente} {...props}>
      {pendente ? <>{girando}{dryRun ? 'Simulando o envio…' : fazendo}</> : children}
    </Botao>
  );
}

interface SyncEskolareProps<T> {
  mutation: UseMutationResult<T, Error, void, unknown>;
  progress?: SyncProgress | null;
  resumo: (d: T) => string;
  oQue: string;              // "pedidos" → "Sincronizando pedidos da Eskolare…"
  ultima?: string;
}

/** Botão de baixar das telas de lista: progresso enquanto roda e toast no fim. */
export function SyncEskolare<T extends { erros: number }>({ mutation, progress, resumo, oQue, ultima }: SyncEskolareProps<T>) {
  const iniciar = () => mutation.mutate(undefined, {
    onSuccess: (d) => (d.erros ? toast.warning : toast.success)(resumo(d)),
    onError: (e) => toast.error(`Falha ao sincronizar ${oQue}: ${mensagemErro(e)}`),
  });
  return (
    <div className="flex shrink-0 items-center gap-3">
      {mutation.isPending
        ? <div className="w-64"><Progresso progress={progress} rotulo={`Sincronizando ${oQue} da Eskolare…`} /></div>
        : ultima && <span className="text-xs text-slate-500 tabular-nums">Atualizado em {ultima}</span>}
      <BotaoBaixar pendente={mutation.isPending} onClick={iniciar} />
    </div>
  );
}
