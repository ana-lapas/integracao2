import { useEffect } from 'react';
import type { ReactNode } from 'react';
import { Botao } from '../ui';
import { ui } from '../../lib/estilos';
import { fmtBRL, fmtDataCurta } from '../../lib/orderStatus';
import type { PedidoAcao } from '../../hooks/useAcoesConciliacao';
import type { ParcelaConciliacao } from '../../types';

interface Props { pedido: PedidoAcao; destino: string; dryRun: boolean; onConfirmar: () => void; onCancelar: () => void; }

/** Confirmação das ações que gravam no Conta Azul, com o que vai acontecer em números. Esc cancela. */
export function ConfirmarAcao({ pedido, destino, dryRun, onConfirmar, onCancelar }: Props) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onCancelar();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onCancelar]);

  const { pg } = pedido;
  const n = pg.installments ?? pg.parcelas.length;
  let titulo: string, corpo: ReactNode, acao: string;
  if (pedido.tipo === 'enviar') {
    titulo = 'Criar a entrada no Conta Azul';
    acao = dryRun ? 'Simular' : 'Criar entrada';
    corpo = (
      <>
        <p>Criar no Conta Azul (<b>{destino}</b>) a entrada do pagamento <b className={ui.num}>{pg.code}</b> ({fmtBRL(pg.amount)}):
          1 conta a receber com <b className={ui.num}>{n} {n === 1 ? 'parcela' : 'parcelas'}</b> em aberto.</p>
        {n > 1 && <p className="text-slate-500">A entrada é do pagamento inteiro: vão todas as {n} parcelas, não só as desta linha.</p>}
        <p className="text-slate-500">A baixa de cada parcela vem depois, quando a Eskolare sacar.</p>
        {dryRun && <p className="text-amber-800">Modo simulação: nada será gravado no Conta Azul.</p>}
      </>
    );
  } else if (pedido.tipo === 'baixar') {
    const { parcelas } = pedido;
    const soma = (f: (p: ParcelaConciliacao) => number) => parcelas.reduce((t, p) => t + f(p), 0);
    const bruto = soma(p => Number(p.gross_amount) || 0), liquido = soma(p => Number(p.net_amount) || 0);
    const taxa = soma(p => (Number(p.commission_amount) || 0) + (Number(p.anticipation_amount) || 0));
    const saques = parcelas.map(p => p.data_saque).filter((d): d is string => !!d).sort();
    const quais = parcelas.length === 1 ? `a parcela ${parcelas[0].installment}/${n}`
      : `as parcelas ${parcelas[0].installment}/${n} a ${parcelas[parcelas.length - 1].installment}/${n}`;
    titulo = parcelas.length === 1 ? `Dar baixa na parcela ${parcelas[0].installment}/${n}` : `Dar baixa em ${parcelas.length} parcelas`;
    acao = 'Dar baixa';
    corpo = (
      <>
        <p>Registrar no Conta Azul ({destino}) o recebimento d{quais} de <b className={ui.num}>{pg.code}</b>, já sacadas pela Eskolare:</p>
        <dl className={`m-0 grid grid-cols-[auto_1fr] gap-x-6 gap-y-1 ${ui.num}`}>
          <dt className="text-slate-500">Valor bruto</dt><dd className="m-0 text-right">{fmtBRL(bruto)}</dd>
          <dt className="text-slate-500">Taxa (comissão + antecipação)</dt><dd className="m-0 text-right">−{fmtBRL(taxa)}</dd>
          <dt className="font-medium">Líquido</dt><dd className="m-0 text-right font-medium">{fmtBRL(liquido)}</dd>
          <dt className="text-slate-500">{saques.length > 1 ? 'Saques' : 'Data do saque'}</dt>
          <dd className="m-0 text-right">{saques.length > 1 && saques[0] !== saques[saques.length - 1]
            ? `${fmtDataCurta(saques[0])} a ${fmtDataCurta(saques[saques.length - 1])}` : fmtDataCurta(saques[0] ?? null)}</dd>
        </dl>
        {parcelas.length > 1 && <p className="text-slate-500">Uma baixa por parcela, cada uma com a data do seu saque.</p>}
        <p className="text-slate-500">É a mesma baixa que o sistema faria sozinho; o botão só a antecipa.</p>
      </>
    );
  } else {
    titulo = 'Recriar a entrada no Conta Azul';
    acao = 'Recriar e enviar';
    corpo = (
      <>
        <p>As parcelas do pagamento <b className={ui.num}>{pg.code}</b> foram <b>apagadas no Conta Azul</b>: a entrada ficou sem parcelas.</p>
        <p>O sistema esquece a entrada antiga (nada é apagado no Conta Azul) e cria uma nova, com {n} {n === 1 ? 'parcela' : 'parcelas'},
          em {destino}. As baixas das parcelas já sacadas entram em seguida.</p>
        <p className="text-slate-500">Se a entrada antiga ainda aparece no Conta Azul, exclua-a lá para não ficar duplicada.</p>
      </>
    );
  }

  return (
    <>
      <div onClick={onCancelar} className="fixed inset-0 z-[900] animate-fundo bg-slate-900/30" />
      <div role="dialog" aria-modal="true" aria-labelledby="confirmar-acao-titulo"
        className="fixed top-1/2 left-1/2 z-[901] box-border w-[480px] max-w-[calc(100vw-2rem)] -translate-x-1/2 -translate-y-1/2 rounded-xl bg-white p-6 font-sans text-sm text-slate-800 shadow-xl">
        <h2 id="confirmar-acao-titulo" className={`${ui.h2} mt-0`}>{titulo}</h2>
        <div className="flex flex-col gap-2 [&_p]:m-0">{corpo}</div>
        <div className="mt-5 flex justify-end gap-2">
          <Botao onClick={onCancelar}>Cancelar</Botao>
          <Botao autoFocus tom="verde" onClick={onConfirmar}>{acao}</Botao>
        </div>
      </div>
    </>
  );
}
