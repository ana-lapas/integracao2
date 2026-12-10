import { Link } from 'react-router-dom';
import type { EskolarePayment, Money } from '../types';
import { Campo, StatusBadge } from './OrderDetails';
import { EnvioBadge, Painel } from './ui';
import { ui } from '../lib/estilos';
import { fmtBRL, fmtData } from '../lib/orderStatus';
import { fmtTaxa, paymentStatusTom, paymentStatusLabel } from '../lib/paymentStatus';

/** Drawer lateral com o detalhe de um pagamento (mesmo estilo do OrderDetails).
 *  Não há dados de cartão: são descartados no sync (PCI). */
export function PaymentDetails({ payment: p, onClose }: { payment: EskolarePayment; onClose: () => void }) {
  const valores: [string, Money][] = [
    ['Subtotal', p.subtotal], ['Desconto', p.discount_amount], ['Juros', p.interest_amount], ['Acréscimo', p.addition_amount],
  ];

  return (
    <Painel titulo={<span className="font-mono">{p.code ?? 'Pagamento'}</span>} rotulo={`Pagamento ${p.code ?? p.eskolare_uid}`} onClose={onClose}>
        <div className="mb-4 flex items-center gap-2 text-[13px]">
          <StatusBadge status={p.status} label={paymentStatusLabel(p.status)} tom={paymentStatusTom(p.status)} />
          {p.charge_status && <span className="text-slate-500">cobrança: {p.charge_status}</span>}
        </div>

        <section className={ui.secao}>
          <h3 className={ui.h3}>Identificação</h3>
          <Campo label="Cliente">{p.customer_name}</Campo>
          <Campo label="Tipo">{p.label || 'Pagamento'}</Campo>
          <Campo label="Pedido">
            {p.order_number ?? '—'}
            {p.order_uid && p.order_number && (
              <> · <Link to={`/orders?search=${encodeURIComponent(p.order_number)}`} onClick={onClose}>Ver pedido</Link></>
            )}
            {!p.order_uid && <span className="text-amber-700"> (pedido ainda não sincronizado)</span>}
          </Campo>
          <Campo label="UID"><span className="font-mono text-xs">{p.eskolare_uid}</span></Campo>
        </section>

        <section className={ui.secao}>
          <h3 className={ui.h3}>Valores</h3>
          {valores.map(([k, v]) => <Campo key={k} label={k}>{fmtBRL(v)}</Campo>)}
          <div className="my-1.5 text-sm font-semibold">Total: {fmtBRL(p.amount)}</div>
          <Campo label="Capturado">{fmtBRL(p.captured_amount)}</Campo>
          <Campo label="Reembolsado">{fmtBRL(p.refunded_amount)}</Campo>
        </section>

        <section className={ui.secao}>
          <h3 className={ui.h3}>Parcelamento</h3>
          <Campo label="Parcelas">{p.installments ?? 1} × {fmtBRL(p.installment_amount)}</Campo>
          <Campo label="Taxa de juros">{fmtTaxa(p.interest_rate)}</Campo>
          <Campo label="Juros mensal">{fmtTaxa(p.monthly_interest_rate)}</Campo>
          <Campo label="Multa por atraso">{fmtBRL(p.late_payment_fine)}</Campo>
        </section>

        <section className={ui.secao}>
          <h3 className={ui.h3}>Forma de pagamento</h3>
          <Campo label="Método">{p.payment_method?.name ?? '—'}</Campo>
          <Campo label="Grupo">{p.payment_method?.group ?? '—'}</Campo>
        </section>

        <section className={ui.secao}>
          <h3 className={ui.h3}>Datas</h3>
          <Campo label="Criado em">{fmtData(p.date_created)}</Campo>
          <Campo label="Pago em">{fmtData(p.date_paid)}</Campo>
          <Campo label="Vencimento">{fmtData(p.due_date)}</Campo>
          <Campo label="Vencimento c/ multa">{fmtData(p.late_payment_due_date)}</Campo>
          <Campo label="Atualizado em">{fmtData(p.date_updated)}</Campo>
        </section>

        <section className={ui.secao}>
          <h3 className={ui.h3}>Sincronização</h3>
          <Campo label="Sincronizado em">{fmtData(p.sincronizado_em)}</Campo>
          <Campo label="Envio ao Conta Azul"><EnvioBadge status={p.status_envio} /></Campo>
          {p.mensagem_erro && <p className={`${ui.erro} break-words`}>{p.mensagem_erro}</p>}
        </section>
    </Painel>
  );
}
