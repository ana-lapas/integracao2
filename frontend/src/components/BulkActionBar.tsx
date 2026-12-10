import { BotaoEnviar } from './BotoesSync';
import { Botao, Progresso } from './ui';
import type { EnvioContaAzul } from '../hooks/useEnvioContaAzul';
import { plural } from '../lib/envioResultado';

/** Barra flutuante no rodapé: seleção, progresso e resultado do envio (em massa ou individual). */
export function BulkActionBar({ envio: e }: { envio: EnvioContaAzul }) {
  const { isPending, data, error } = e.envio;
  const n = e.marcados.size;
  if (!n && !isPending && !data && !error) return null;

  return (
    <div className="fixed bottom-5 left-1/2 z-[800] box-border w-max max-w-[calc(100vw-2rem)] -translate-x-1/2 rounded-xl border border-slate-200 bg-white px-5 py-3 font-sans text-sm text-slate-800 shadow-xl">
      {!isPending && error && <div role="alert" className="mb-2 text-red-700">{error.message}</div>}
      {!isPending && data && (
        <div role="status" className="mb-2">
          {data.dry_run && <strong>Simulação, nada foi enviado: </strong>}
          {plural(data.receitas ?? 0, 'entrada criada', 'entradas criadas')} em aberto ({plural(data.parcelas ?? 0, 'parcela', 'parcelas')}), {plural(data.erros, 'erro', 'erros')}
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

      {isPending ? (
        <Progresso progress={e.progress} rotulo={e.dryRun ? 'Simulando envio…' : 'Enviando para o Conta Azul…'} />
      ) : (
        <div className="flex flex-wrap items-center gap-3">
          {n > 0 && (
            <BotaoEnviar dryRun={e.dryRun} disabled={e.ocupado} onClick={() => e.enviar([...e.marcados.values()])}>
              Enviar {plural(n, 'selecionado', 'selecionados')} para Conta Azul
            </BotaoEnviar>
          )}
          <Botao tom="discreto" onClick={() => { e.limpar(); e.envio.reset(); }}>{n ? 'Limpar seleção' : 'Fechar'}</Botao>
        </div>
      )}
    </div>
  );
}
