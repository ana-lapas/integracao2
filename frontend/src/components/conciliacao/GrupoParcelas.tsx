import { memo } from 'react';
import { ChevronRight, Landmark, LoaderCircle, RotateCw, Upload, Wrench } from 'lucide-react';
import { Badge } from '../ui';
import { ReconBadge } from './ReconBadge';
import { useTransacoesGrupo } from '../../hooks/useConciliacao';
import {
  BATCH_STATUS, CA, COLUNAS, dicaBloqueio, ESTADO, EVENTOS, RECON, TX_STATUS,
  type AcaoGrupo, type GrupoParcelas, type Intervalo,
} from '../../lib/conciliacao';
import { mensagemErro } from '../../lib/apiError';
import { ui } from '../../lib/estilos';
import { fmtBRL, fmtDataCurta } from '../../lib/orderStatus';
import type { ParcelaConciliacao, TransacaoEskolare } from '../../types';

const ICONE: Record<AcaoGrupo, typeof Upload> = { enviar: Upload, baixar: Landmark, reenviar: RotateCw, recriar: Wrench };
const dia = (iso: string | null) => (iso ? new Date(iso).toLocaleDateString('pt-BR') : '—');
const faixaDatas = ({ de, ate }: Intervalo) => (!de ? '—' : de.slice(0, 10) === ate?.slice(0, 10) ? dia(de) : `${dia(de)} a ${dia(ate)}`);

/** O que está por trás do estado consolidado, para o tooltip: Eskolare, Conta Azul e valores. */
function detalhes(g: GrupoParcelas): string {
  const p = g.parcelas[0];
  const linhas = [
    ESTADO[g.estado].dica,
    `Eskolare: ${BATCH_STATUS[p.batch_status]?.label ?? p.batch_status}`,
    `Conta Azul: ${CA[p.ca_status]?.label ?? p.ca_status}${p.ca_motivo ? ` (${p.ca_motivo})` : ''}`,
    `Valores: ${RECON[p.recon_status]?.label ?? p.recon_status}`,
  ];
  return linhas.join('\n');
}

interface Props {
  g: GrupoParcelas; total: number; aberto: boolean; ocupado: boolean;
  onAlternar: (chave: string) => void; onAcao: (g: GrupoParcelas) => void;
}

/**
 * Linha = grupo de parcelas consecutivas iguais (mesmo batch, situação e valores). Batch, valores,
 * liquidação e saque aparecem 1×; a situação é uma coluna só, com no máximo 1 botão.
 */
export const GrupoParcelasLinha = memo(function GrupoParcelasLinha({ g, total, aberto, ocupado, onAlternar, onAcao }: Props) {
  const info = ESTADO[g.estado];
  const processando = ocupado || g.estado === 'PROCESSANDO';
  const motivoBloqueio = g.estado === 'BLOQUEADO' ? g.parcelas[0].ca_motivo : null;
  const Icone = info.acao ? ICONE[info.acao] : null;
  const n = g.parcelas.length;
  return (
    <>
      <tr className={`${ui.linha} cursor-pointer`} onClick={() => onAlternar(g.chave)}>
        <td className={`${ui.td} w-8 pl-6!`}>
          <button type="button" aria-expanded={aberto} aria-label={`${aberto ? 'Fechar' : 'Ver'} parcelas ${g.rotulo}`}
            onClick={e => { e.stopPropagation(); onAlternar(g.chave); }}
            className="flex cursor-pointer items-center rounded border-0 bg-transparent p-0.5 text-slate-500 hover:bg-slate-200">
            <ChevronRight size={16} aria-hidden className={`transition-transform duration-150 ${aberto ? 'rotate-90' : ''}`} />
          </button>
        </td>
        <td className={`${ui.td} ${ui.num} whitespace-nowrap`}>
          {g.rotulo}{n > 1 && <span className="ml-1 text-xs text-slate-400">({n})</span>}
        </td>
        <td className={`${ui.td} ${ui.num} font-mono text-xs`}>{g.batch_number ?? '—'}</td>
        <td className={`${ui.td} ${ui.num} text-right`} title={g.diferencas.join('\n') || undefined}>
          {fmtBRL(g.bruto)}{g.diferencas.length > 0 && <span className="text-slate-400">*</span>}
        </td>
        <td className={`${ui.td} ${ui.num} text-right`}>{fmtBRL(g.taxa)}</td>
        <td className={`${ui.td} ${ui.num} text-right font-medium`}>{fmtBRL(g.liquido)}</td>
        <td className={`${ui.td} ${ui.num} whitespace-nowrap text-[13px]`} title="Quando a Eskolare liquidou (venda)">{faixaDatas(g.liquidacao)}</td>
        <td className={`${ui.td} ${ui.num} text-[13px]`} title={g.saques.length > 1 ? g.saques.join('\n') : undefined}>
          {g.saques.length === 0 ? <span className="text-slate-400">—</span> : (
            <span className="whitespace-nowrap">
              <span className="font-mono text-xs">{g.saques.length === 1 ? g.saques[0] : `${g.saques.length} saques`}</span>
              <span className="text-slate-500"> · {faixaDatas(g.dataSaque)}</span>
            </span>
          )}
        </td>
        <td className={ui.td}>
          <span className="flex items-center gap-2">
            <Badge tom={processando ? 'azul' : info.tom} icone={processando ? LoaderCircle : undefined} title={detalhes(g)}>
              {processando ? 'Processando' : info.label}
            </Badge>
            {motivoBloqueio && (
              <span className="text-xs text-slate-500" title={`${motivoBloqueio}. ${dicaBloqueio(motivoBloqueio).fazer}`}>
                {dicaBloqueio(motivoBloqueio).curto}
              </span>
            )}
            {Icone && info.botao && !processando && (
              <button type="button" onClick={e => { e.stopPropagation(); onAcao(g); }}
                aria-label={`${info.botao}: parcelas ${g.rotulo}`} title={info.dica}
                className="inline-flex cursor-pointer items-center gap-1 rounded-md border-0 bg-emerald-600/10 px-2 py-0.5 font-sans text-xs font-medium whitespace-nowrap text-emerald-800
                  transition-colors duration-150 hover:bg-emerald-600/20 focus-visible:ring-2 focus-visible:ring-blue-400 focus-visible:outline-none">
                <Icone size={12} aria-hidden />{info.botao}
              </button>
            )}
          </span>
        </td>
      </tr>
      {aberto && <GrupoExpansao g={g} total={total} />}
    </>
  );
});

/** Parcelas do grupo, uma a uma, com as transações de cada (1 chamada, só quando o grupo abre). */
function GrupoExpansao({ g, total }: { g: GrupoParcelas; total: number }) {
  const txs = useTransacoesGrupo(g.batch_uid, g.parcelas.map(p => p.installment), true);
  return (
    <tr>
      <td colSpan={COLUNAS} className="border-0 bg-slate-50/70 px-3 py-2 pl-14">
        {txs.isError && (
          <p className="m-0 mb-2 text-xs text-red-700">
            {mensagemErro(txs.error)} <button type="button" className={`${ui.link} cursor-pointer border-0 bg-transparent p-0 text-xs`} onClick={() => txs.refetch()}>Tentar de novo</button>
          </p>
        )}
        <div className="flex max-w-4xl flex-col gap-3">
          {g.parcelas.map(p => (
            <ParcelaDetalhe key={p.installment} p={p} total={total} txs={txs.data?.[String(p.installment)]} carregando={txs.isLoading} />
          ))}
        </div>
      </td>
    </tr>
  );
}

function ParcelaDetalhe({ p, total, txs, carregando }: {
  p: ParcelaConciliacao; total: number; txs: TransacaoEskolare[] | undefined; carregando: boolean;
}) {
  return (
    <section aria-label={`Parcela ${p.installment}/${total}`} className="text-xs">
      <div className="mb-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-slate-600">
        <strong className={`${ui.num} text-slate-800`}>{p.installment}/{total}</strong>
        <span className={ui.num}>bruto {fmtBRL(p.gross_amount)} · líquido {fmtBRL(p.net_amount)}</span>
        <span>Eskolare: {BATCH_STATUS[p.batch_status]?.label ?? p.batch_status}</span>
        <span title={p.ca_motivo ?? undefined}>Conta Azul: {CA[p.ca_status]?.label ?? p.ca_status}{p.conta_azul_baixa_id ? ` (baixa ${p.conta_azul_baixa_id})` : ''}</span>
        {p.recon_status !== 'OK' && <ReconBadge status={p.recon_status} />}
        {p.ca_motivo && p.ca_status === 'ERRO' && <span className="text-red-700">{p.ca_motivo}</span>}
      </div>
      {carregando && <span className="text-slate-500">Buscando transações…</span>}
      {txs && (
        <table className="w-full border-collapse" aria-label={`Transações da parcela ${p.installment}`}>
          <thead>
            <tr className="text-left text-slate-500">
              <th className="py-1 pr-3 font-medium">Evento</th><th className="py-1 pr-3 font-medium">Situação</th>
              <th className="py-1 pr-3 font-medium">Liquidação</th><th className="py-1 pr-3 font-medium">Saque</th>
              <th className="py-1 text-right font-medium">Valor</th>
            </tr>
          </thead>
          <tbody>
            {txs.map(t => (
              <tr key={t.eskolare_uid} className={t.event === 'chargeback' ? 'text-red-700' : ''}>
                <td className="py-1 pr-3">{EVENTOS[t.event] ?? t.event}</td>
                <td className="py-1 pr-3">{TX_STATUS[t.status] ?? t.status}</td>
                <td className={`py-1 pr-3 ${ui.num}`}>{fmtDataCurta(t.date)}</td>
                <td className={`py-1 pr-3 ${ui.num}`}>{t.withdrawal_code ? `${t.withdrawal_code} · ${fmtDataCurta(t.withdrawal_date)}` : '—'}</td>
                <td className={`py-1 text-right ${ui.num}`}>{t.type === 'debit' ? '−' : ''}{fmtBRL(t.amount)}</td>
              </tr>
            ))}
            {txs.length === 0 && <tr><td colSpan={5} className="py-1 text-slate-500">Nenhuma transação.</td></tr>}
          </tbody>
        </table>
      )}
    </section>
  );
}
