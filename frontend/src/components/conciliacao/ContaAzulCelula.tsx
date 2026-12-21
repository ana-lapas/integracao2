import { Landmark, LoaderCircle, RotateCw, Upload } from 'lucide-react';
import { Badge } from '../ui';
import { ACAO_CA, CA, dicaBloqueio } from '../../lib/conciliacao';
import type { ParcelaConciliacao } from '../../types';

const ICONE = { enviar: Upload, baixar: Landmark, reenviar: RotateCw };

interface Props { p: ParcelaConciliacao; ocupada: boolean; onAcao: (p: ParcelaConciliacao) => void; }

/** Situação no Conta Azul (motivo no tooltip) + no máximo UM botão, só quando a ação vale. */
export function ContaAzulCelula({ p, ocupada, onAcao }: Props) {
  const { label, tom, dica } = CA[p.ca_status] ?? { label: p.ca_status, tom: 'cinza' as const, dica: '' };
  const enviando = ocupada || p.ca_status === 'ENVIANDO';
  const bloqueado = p.ca_status === 'NAO_ENVIADO' && !p.ca_acao && !!p.ca_motivo;
  return (
    <span className="flex items-center gap-2">
      <Badge tom={enviando ? 'azul' : tom} icone={enviando ? LoaderCircle : undefined} title={p.ca_motivo ?? dica}>
        {enviando ? 'Enviando' : label}
      </Badge>
      {bloqueado && (() => {   // o envio recusaria: o motivo no lugar do botão
        const d = dicaBloqueio(p.ca_motivo!);
        return <span className="text-xs text-slate-500" title={`${p.ca_motivo}. ${d.fazer}`}>{d.curto}</span>;
      })()}
      {p.ca_acao && !enviando && (() => {
        const Icone = ICONE[p.ca_acao];
        return (
          <button type="button" onClick={e => { e.stopPropagation(); onAcao(p); }}
            aria-label={`${ACAO_CA[p.ca_acao]} a parcela ${p.installment}`}
            className="inline-flex cursor-pointer items-center gap-1 rounded-md border-0 bg-emerald-600/10 px-2 py-0.5 font-sans text-xs font-medium text-emerald-800
              transition-colors duration-150 hover:bg-emerald-600/20 focus-visible:ring-2 focus-visible:ring-blue-400 focus-visible:outline-none">
            <Icone size={12} aria-hidden />{ACAO_CA[p.ca_acao]}
          </button>
        );
      })()}
    </span>
  );
}
