import type { ButtonHTMLAttributes } from 'react';
import type { UseMutationResult } from '@tanstack/react-query';
import { Download, LoaderCircle, Upload } from 'lucide-react';
import { toast } from 'sonner';
import { Botao, Progresso, SeloSimulacao } from './ui';
import { mensagemErro } from '../lib/apiError';
import type { SyncProgress } from '../types';

type Props = ButtonHTMLAttributes<HTMLButtonElement> & { pendente?: boolean };

const girando = <LoaderCircle size={16} className="animate-spin" aria-hidden />;

/** PADRÃO: todo botão que traz dados para o banco (⬇️, azul). */
export function BotaoBaixar({ pendente, disabled, children = 'Sincronizar Eskolare', ...props }: Props) {
  return (
    <Botao tom="azul" icone={pendente ? undefined : Download} disabled={disabled || pendente} {...props}>
      {pendente ? <>{girando}Sincronizando…</> : children}
    </Botao>
  );
}

/** PADRÃO: todo botão que envia ao financeiro (⬆️, verde). Em simulação, o selo vem junto. */
export function BotaoEnviar({ pendente, disabled, dryRun, children = 'Enviar para Conta Azul', ...props }: Props & { dryRun: boolean }) {
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <Botao tom="verde" icone={pendente ? undefined : Upload} disabled={disabled || pendente} {...props}>
        {pendente ? <>{girando}{dryRun ? 'Simulando…' : 'Enviando…'}</> : children}
      </Botao>
      {dryRun && <SeloSimulacao />}
    </span>
  );
}

interface SyncEskolareProps<T> {
  mutation: UseMutationResult<T, Error, void, unknown>;
  progress?: SyncProgress | null;
  resumo: (d: T) => string;
  ultima?: string;
}

/** Botão de baixar das telas de lista: progresso enquanto roda e toast no fim. */
export function SyncEskolare<T extends { erros: number }>({ mutation, progress, resumo, ultima }: SyncEskolareProps<T>) {
  const iniciar = () => mutation.mutate(undefined, {
    onSuccess: (d) => (d.erros ? toast.warning : toast.success)(resumo(d)),
    onError: (e) => toast.error(`Falha ao sincronizar: ${mensagemErro(e)}`),
  });
  return (
    <div className="flex min-w-52 flex-col items-end gap-1.5">
      <BotaoBaixar pendente={mutation.isPending} onClick={iniciar} />
      {mutation.isPending ? <Progresso progress={progress} /> : ultima && <span className="text-xs text-slate-400">Última: {ultima}</span>}
    </div>
  );
}
