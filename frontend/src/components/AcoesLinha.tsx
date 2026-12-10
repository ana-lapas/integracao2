import type { LucideIcon } from 'lucide-react';
import { Eye, Pencil, RotateCcw, Send, Trash2 } from 'lucide-react';
import type { AcoesEnvio } from '../lib/envioStatus';

interface IconeProps { icone: LucideIcon; dica: string; cor?: string; disabled?: boolean; onClick: () => void; }

function Icone({ icone: I, dica, cor = 'hover:text-blue-600', disabled, onClick }: IconeProps) {
  return (   // title no span: a dica aparece mesmo com o botão desabilitado
    <span title={dica}>
      <button type="button" aria-label={dica} disabled={disabled} onClick={onClick}
        className={`inline-flex size-7 cursor-pointer items-center justify-center rounded-lg border-0 bg-transparent p-0 text-slate-500 transition-colors duration-150
          enabled:hover:bg-slate-200 disabled:cursor-not-allowed disabled:opacity-30 focus-visible:ring-2 focus-visible:ring-blue-300 focus-visible:outline-none ${cor}`}>
        <I size={16} aria-hidden />
      </button>
    </span>
  );
}

interface Props {
  onEditar: () => void;
  onDetalhes?: () => void;
  /** Ausente (Clientes): só editar */
  envio?: { acoes: AcoesEnvio; ocupado: boolean; onEnviar: () => void; onIgnorar: () => void; onRestaurar: () => void };
}

/** Ações no fim da linha: visíveis no hover, com foco do teclado e em telas de toque. Use em <tr className={ui.linha}>. */
export function AcoesLinha({ onEditar, onDetalhes, envio }: Props) {
  return (
    <div onClick={e => e.stopPropagation()}
      className="flex justify-end gap-0.5 opacity-0 transition-opacity group-focus-within:opacity-100 group-hover:opacity-100 pointer-coarse:opacity-100">
      {onDetalhes && <Icone icone={Eye} dica="Ver detalhes" onClick={onDetalhes} />}
      <Icone icone={Pencil} dica="Editar" onClick={onEditar} />
      {envio && (
        <>
          <Icone icone={Send} cor="hover:text-emerald-600" disabled={!(envio.acoes.enviar || envio.acoes.escolher) || envio.ocupado} onClick={envio.onEnviar}
            dica={envio.acoes.motivo ? `Enviar para o Conta Azul (${envio.acoes.motivo})` : 'Enviar para o Conta Azul'} />
          {envio.acoes.restaurar.length
            ? <Icone icone={RotateCcw} dica="Restaurar" disabled={envio.ocupado} onClick={envio.onRestaurar} />
            : <Icone icone={Trash2} dica="Ignorar" cor="hover:text-red-600" disabled={!envio.acoes.ignorar.length || envio.ocupado} onClick={envio.onIgnorar} />}
        </>
      )}
    </div>
  );
}
