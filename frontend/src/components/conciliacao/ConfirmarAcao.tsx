import { useEffect } from 'react';
import type { ReactNode } from 'react';
import { Botao } from '../ui';
import { ui } from '../../lib/estilos';
import { fmtBRL, fmtDataCurta } from '../../lib/orderStatus';
import type { PedidoAcao } from '../../hooks/useAcoesConciliacao';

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
    titulo = 'Enviar ao Conta Azul';
    acao = dryRun ? 'Simular envio' : 'Enviar';
    corpo = (
      <>
        <p>Enviar o pagamento <b className={ui.num}>{pg.code}</b> ({fmtBRL(pg.amount)}) para <b>{destino}</b>:
          1 entrada com <b className={ui.num}>{n} {n === 1 ? 'parcela' : 'parcelas'}</b> em aberto.</p>
        {n > 1 && <p className="text-slate-500">O envio é do pagamento inteiro: vão todas as {n} parcelas, não só esta.</p>}
        <p className="text-slate-500">A baixa de cada parcela entra sozinha quando a Eskolare sacar.</p>
        {dryRun && <p className="text-amber-800">Modo simulação: nada será gravado no Conta Azul.</p>}
      </>
    );
  } else if (pedido.tipo === 'baixar') {
    const { p } = pedido;
    const taxa = (Number(p.commission_amount) || 0) + (Number(p.anticipation_amount) || 0);
    titulo = `Dar baixa na parcela ${p.installment}/${n}`;
    acao = 'Dar baixa';
    corpo = (
      <>
        <p>Registrar no Conta Azul ({destino}) o recebimento da parcela {p.installment} de <b className={ui.num}>{pg.code}</b>:</p>
        <dl className={`m-0 grid grid-cols-[auto_1fr] gap-x-6 gap-y-1 ${ui.num}`}>
          <dt className="text-slate-500">Valor bruto</dt><dd className="m-0 text-right">{fmtBRL(p.gross_amount)}</dd>
          <dt className="text-slate-500">Taxa (comissão + antecipação)</dt><dd className="m-0 text-right">−{fmtBRL(taxa)}</dd>
          <dt className="font-medium">Líquido</dt><dd className="m-0 text-right font-medium">{fmtBRL(p.net_amount)}</dd>
          <dt className="text-slate-500">Data do saque</dt><dd className="m-0 text-right">{fmtDataCurta(p.data_saque)}</dd>
        </dl>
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
