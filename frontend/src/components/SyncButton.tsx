import type { UseMutationResult } from '@tanstack/react-query';
import type { SyncProgress } from '../types';

interface SyncButtonProps<TResult> {
  mutation: UseMutationResult<TResult, Error, void, unknown>;
  label: string;
  successLabel: (data: TResult) => string;
  /** Opcional (sync via SSE): renderiza barra de progresso enquanto roda */
  progress?: SyncProgress | null;
  /** Cor de fundo do botão (padrão: azul). Cinza enquanto sincroniza. */
  color?: string;
}

/**
 * Botão de sync reutilizável.
 *
 * SRP: só renderiza o botão + estado (idle/loading/progresso/success/error).
 * Não sabe qual endpoint está chamando.
 */
export function SyncButton<TResult>({ mutation, label, successLabel, progress, color = '#1f4e79' }: SyncButtonProps<TResult>) {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
    <div style={{ display: 'flex', gap: 12, alignItems: 'center', flexWrap: 'wrap' }}>
      <button
        onClick={() => mutation.mutate()}
        disabled={mutation.isPending}
        style={{
          padding: '10px 20px',
          background: mutation.isPending ? '#6c757d' : color,
          color: 'white',
          border: 0,
          borderRadius: 8,
          cursor: mutation.isPending ? 'not-allowed' : 'pointer',
        }}
      >
        {mutation.isPending ? '⏳ Sincronizando...' : label}
      </button>

      {mutation.isSuccess && mutation.data != null && (
        <span style={{ color: '#28a745' }}>✅ {successLabel(mutation.data)}</span>
      )}
      {mutation.isError && (
        <span style={{ color: '#dc3545' }}>❌ {mutation.error.message}</span>
      )}
    </div>

    {mutation.isPending && progress !== undefined && (
      <div style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 13 }}>
        {progress && progress.total > 0 ? (
          <>
            <progress value={progress.atual} max={progress.total} style={{ width: 260 }} />
            <span>{progress.atual}/{progress.total}</span>
          </>
        ) : (
          // Antes do 1º evento com total (ex.: orders com full_details: ~10 s na 1ª página)
          // mostra barra indeterminada (animada) em vez de nada
          <>
            <progress style={{ width: 260 }} />
            <span>Aguardando a Eskolare…</span>
          </>
        )}
      </div>
    )}
    </div>
  );
}