import { useEffect } from 'react';
import { Link } from 'react-router-dom';
import type { EskolarePayment, Money } from '../types';
import { Campo, StatusBadge } from './OrderDetails';
import { fmtBRL, fmtData } from '../lib/orderStatus';
import { fmtTaxa, paymentStatusCor, paymentStatusLabel } from '../lib/paymentStatus';

const section: React.CSSProperties = { marginBottom: 20 };
const h3: React.CSSProperties = { fontSize: 15, margin: '0 0 8px', borderBottom: '1px solid #eee', paddingBottom: 4 };

/** Drawer lateral com o detalhe de um pagamento (mesmo estilo do OrderDetails).
 *  Não há dados de cartão: são descartados no sync (PCI). */
export function PaymentDetails({ payment: p, onClose }: { payment: EskolarePayment; onClose: () => void }) {
  // Fecha com Esc
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  const valores: [string, Money][] = [
    ['Subtotal', p.subtotal], ['Desconto', p.discount_amount], ['Juros', p.interest_amount], ['Acréscimo', p.addition_amount],
  ];

  return (
    <>
      <div onClick={onClose} style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,.3)', zIndex: 900 }} />
      <aside role="dialog" aria-label={`Pagamento ${p.code ?? p.eskolare_uid}`}
        style={{ position: 'fixed', top: 0, right: 0, bottom: 0, width: 520, maxWidth: '100%', background: '#fff',
                 zIndex: 901, overflowY: 'auto', padding: 24, boxShadow: '-4px 0 12px rgba(0,0,0,.15)', fontFamily: 'system-ui' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 }}>
          <h2 style={{ margin: 0, fontSize: 18, fontFamily: 'monospace' }}>{p.code ?? 'Pagamento'}</h2>
          <button onClick={onClose} aria-label="Fechar">✕</button>
        </div>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center', marginBottom: 16, fontSize: 13 }}>
          <StatusBadge status={p.status} label={paymentStatusLabel(p.status)} cor={paymentStatusCor(p.status)} />
          {p.charge_status && <span style={{ color: '#666' }}>cobrança: {p.charge_status}</span>}
        </div>

        <section style={section}>
          <h3 style={h3}>Identificação</h3>
          <Campo label="Tipo">{p.label || 'Pagamento'}</Campo>
          <Campo label="Pedido">
            {p.order_number ?? '—'}
            {p.order_uid && p.order_number && (
              <> · <Link to={`/orders?search=${encodeURIComponent(p.order_number)}`} onClick={onClose}>Ver pedido</Link></>
            )}
            {!p.order_uid && <span style={{ color: '#b8860b' }}> (pedido ainda não sincronizado)</span>}
          </Campo>
          <Campo label="UID"><span style={{ fontFamily: 'monospace', fontSize: 12 }}>{p.eskolare_uid}</span></Campo>
        </section>

        <section style={section}>
          <h3 style={h3}>Valores</h3>
          {valores.map(([k, v]) => <Campo key={k} label={k}>{fmtBRL(v)}</Campo>)}
          <div style={{ fontSize: 14, fontWeight: 600, margin: '6px 0' }}>Total: {fmtBRL(p.amount)}</div>
          <Campo label="Capturado">{fmtBRL(p.captured_amount)}</Campo>
          <Campo label="Reembolsado">{fmtBRL(p.refunded_amount)}</Campo>
        </section>

        <section style={section}>
          <h3 style={h3}>Parcelamento</h3>
          <Campo label="Parcelas">{p.installments ?? 1} × {fmtBRL(p.installment_amount)}</Campo>
          <Campo label="Taxa de juros">{fmtTaxa(p.interest_rate)}</Campo>
          <Campo label="Juros mensal">{fmtTaxa(p.monthly_interest_rate)}</Campo>
          <Campo label="Multa por atraso">{fmtBRL(p.late_payment_fine)}</Campo>
        </section>

        <section style={section}>
          <h3 style={h3}>Forma de pagamento</h3>
          <Campo label="Método">{p.payment_method?.name ?? '—'}</Campo>
          <Campo label="Grupo">{p.payment_method?.group ?? '—'}</Campo>
        </section>

        <section style={section}>
          <h3 style={h3}>Datas</h3>
          <Campo label="Criado em">{fmtData(p.date_created)}</Campo>
          <Campo label="Pago em">{fmtData(p.date_paid)}</Campo>
          <Campo label="Vencimento">{fmtData(p.due_date)}</Campo>
          <Campo label="Vencimento c/ multa">{fmtData(p.late_payment_due_date)}</Campo>
          <Campo label="Atualizado em">{fmtData(p.date_updated)}</Campo>
        </section>

        <section style={section}>
          <h3 style={h3}>Sincronização</h3>
          <Campo label="Sincronizado em">{fmtData(p.sincronizado_em)}</Campo>
          <Campo label="Envio ao Conta Azul">{p.status_envio}</Campo>
        </section>
      </aside>
    </>
  );
}
