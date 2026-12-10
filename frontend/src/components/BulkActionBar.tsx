import type { UseMutationResult } from '@tanstack/react-query';
import { Botao } from './ui';
import type { SyncProgress, SyncStreamDone } from '../types';

interface Props {
  selecionados: number;
  dryRun: boolean;
  pronto: boolean;   // status do Conta Azul já carregado
  envio: UseMutationResult<SyncStreamDone, Error, { payment_uids: string[] }>;
  progress: SyncProgress | null;
  onEnviar: () => void;
  onLimpar: () => void;
}

const plural = (n: number, um: string, varios: string) => `${n} ${n === 1 ? um : varios}`;

/** Barra fixa no rodapé: seleção, progresso e resultado do envio (em massa ou individual). */
export function BulkActionBar({ selecionados, dryRun, pronto, envio, progress, onEnviar, onLimpar }: Props) {
  const { isPending, data, error } = envio;
  if (!selecionados && !isPending && !data && !error) return null;

  return (
    <div className="fixed inset-x-0 bottom-0 z-[800] box-border border-0 border-t border-slate-200 bg-white px-6 py-3 font-sans text-sm text-slate-800 shadow-[0_-4px_12px_rgba(0,0,0,.08)]">
      {!isPending && error && <div role="alert" className="mb-2 text-red-700">❌ {error.message}</div>}
      {!isPending && data && (
        <div role="status" className="mb-2">
          {data.erros ? '⚠️' : '✅'} {data.dry_run && <strong>[simulação, nada foi enviado] </strong>}
          {plural(data.receitas ?? 0, 'receita', 'receitas')}, {plural(data.baixas ?? 0, 'baixa', 'baixas')}, {plural(data.erros, 'erro', 'erros')}
          {!!data.verificar_manual && `, ${data.verificar_manual} para verificar no Conta Azul`}
          {!!data.pulados?.length && (
            <details className="mt-1 text-slate-600">
              <summary className="cursor-pointer">{plural(data.pulados.length, 'pagamento não enviado', 'pagamentos não enviados')}</summary>
              <ul className="my-1 max-h-32 overflow-y-auto pl-5">
                {data.pulados.map(p => <li key={p.code}><span className="font-mono">{p.code}</span>: {p.motivo}</li>)}
              </ul>
            </details>
          )}
        </div>
      )}

      <div className="flex flex-wrap items-center gap-3">
        {isPending ? (
          <>
            <span>⏳ {dryRun ? 'Simulando' : 'Enviando'} {plural(envio.variables.payment_uids.length, 'pagamento', 'pagamentos')}…</span>
            {progress?.total ? <progress value={progress.atual} max={progress.total} /> : <progress />}
          </>
        ) : (
          <>
            {selecionados > 0 && (
              <>
                <strong>{plural(selecionados, 'pagamento selecionado', 'pagamentos selecionados')}</strong>
                <Botao tom="primario" disabled={!pronto} onClick={onEnviar}>Enviar para Conta Azul</Botao>
                {dryRun && <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs text-amber-800">🧪 modo simulação</span>}
              </>
            )}
            <Botao onClick={onLimpar}>{selecionados ? 'Limpar' : 'Fechar'}</Botao>
          </>
        )}
      </div>
    </div>
  );
}
