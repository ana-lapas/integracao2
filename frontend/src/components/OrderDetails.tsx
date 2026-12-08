import { useEffect } from 'react';
import type { EskolareOrder, Money, OrderGroup } from '../types';
import { fmtBRL, fmtCPF, fmtData, statusCor, statusLabel } from '../lib/orderStatus';

const nomeAluno = (g: OrderGroup) => {
  const s = g.enrollment?.student;
  return [s?.first_name, s?.last_name].filter(Boolean).join(' ') || '—';
};

const section: React.CSSProperties = { marginBottom: 20 };
const h3: React.CSSProperties = { fontSize: 15, margin: '0 0 8px', borderBottom: '1px solid #eee', paddingBottom: 4 };
const cell: React.CSSProperties = { padding: '4px 8px', borderBottom: '1px solid #f1f1f1', fontSize: 13, textAlign: 'left' };

export function Campo({ label, children }: { label: string; children: React.ReactNode }) {
  return <div style={{ fontSize: 13, marginBottom: 4 }}><span style={{ color: '#666' }}>{label}:</span> {children ?? '—'}</div>;
}

/** Badge colorido de status. Padrão: mapa de status de orders; `label`/`cor` permitem outros mapas (ex.: payments). */
export function StatusBadge({ status, label, cor }: { status: string; label?: string; cor?: string }) {
  return (
    <span style={{ background: cor ?? statusCor(status), color: '#fff', borderRadius: 10, padding: '2px 8px', fontSize: 12, whiteSpace: 'nowrap' }}>
      {label ?? statusLabel(status)}
    </span>
  );
}

/** Drawer lateral com o detalhe completo de uma order (dados já carregados na listagem). */
export function OrderDetails({ order, onClose }: { order: EskolareOrder; onClose: () => void }) {
  // Fecha com Esc
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  const groups = order.groups ?? [];
  const breakdown: [string, Money][] = [
    ['Subtotal', order.subtotal_price], ['Desconto', order.discount_amount], ['Juros', order.interest_amount],
    ['Taxa', order.tax_amount], ['Acréscimo', order.addition_amount],
  ];

  return (
    <>
      <div onClick={onClose} style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,.3)', zIndex: 900 }} />
      <aside role="dialog" aria-label={`Pedido ${order.order_number}`}
        style={{ position: 'fixed', top: 0, right: 0, bottom: 0, width: 560, maxWidth: '100%', background: '#fff',
                 zIndex: 901, overflowY: 'auto', padding: 24, boxShadow: '-4px 0 12px rgba(0,0,0,.15)', fontFamily: 'system-ui' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 }}>
          <h2 style={{ margin: 0, fontSize: 18 }}>Pedido {order.order_number}</h2>
          <button onClick={onClose} aria-label="Fechar">✕</button>
        </div>
        <div style={{ marginBottom: 16 }}><StatusBadge status={order.status} /></div>

        <section style={section}>
          <h3 style={h3}>Cliente</h3>
          <Campo label="Nome">{order.customer_name}</Campo>
          <Campo label="E-mail">{order.customer_email}</Campo>
          <Campo label="CPF">{fmtCPF(order.customer_cpf)}</Campo>
          <Campo label="Telefone">{order.customer_phone}</Campo>
        </section>

        <section style={section}>
          <h3 style={h3}>Alunos ({groups.length})</h3>
          {groups.length === 0 && <p style={{ fontSize: 13 }}>—</p>}
          {groups.map(g => (
            <Campo key={g.uid} label={nomeAluno(g)}>
              {g.enrollment?.showcase?.grade ?? '—'}{g.enrollment?.showcase?.parent_grade ? ` (${g.enrollment.showcase.parent_grade})` : ''}
            </Campo>
          ))}
        </section>

        <section style={section}>
          <h3 style={h3}>Produtos</h3>
          <table style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead><tr><th style={cell}>Produto</th><th style={cell}>Qtd</th><th style={cell}>Unitário</th><th style={cell}>Aluno</th></tr></thead>
            <tbody>
              {groups.flatMap(g => (g.lines ?? []).map(l => (
                <tr key={l.uid}>
                  <td style={cell}>{l.product?.title ?? '—'}</td>
                  <td style={cell}>{l.quantity}</td>
                  <td style={cell}>{fmtBRL(l.selling_price)}</td>
                  <td style={cell}>{nomeAluno(g)}</td>
                </tr>
              )))}
            </tbody>
          </table>
        </section>

        <section style={section}>
          <h3 style={h3}>Pagamentos</h3>
          {(order.payments ?? []).length === 0 && <p style={{ fontSize: 13 }}>—</p>}
          {(order.payments ?? []).map(p => (
            <div key={p.uid} style={{ fontSize: 13, marginBottom: 8 }}>
              <strong>{p.payment_method?.name ?? p.payment_method?.group ?? '—'}</strong>
              {' · '}{p.installments ?? 1}× {fmtBRL(p.installment_amount)} = {fmtBRL(p.total)}
              {' · '}{p.status ?? '—'}{p.charge_status ? ` (${p.charge_status})` : ''}
              {' · '}autorizado em {fmtData(p.auth_date)}
            </div>
          ))}
        </section>

        <section style={section}>
          <h3 style={h3}>Valores</h3>
          {breakdown.map(([k, v]) => <Campo key={k} label={k}>{fmtBRL(v)}</Campo>)}
          <div style={{ fontSize: 14, fontWeight: 600, marginTop: 6 }}>Total: {fmtBRL(order.total)}</div>
        </section>

        {(order.tags ?? []).length > 0 && (
          <section style={section}>
            <h3 style={h3}>Tags</h3>
            {(order.tags ?? []).map(t => (
              <span key={t} style={{ background: '#e9ecef', borderRadius: 10, padding: '2px 8px', fontSize: 12, marginRight: 6 }}>{t}</span>
            ))}
          </section>
        )}

        <section style={section}>
          <h3 style={h3}>Metadados</h3>
          <Campo label="Grupo">{order.order_group}</Campo>
          <Campo label="External ID">{order.external_id}</Campo>
          <Campo label="Tipo">{order.type}</Campo>
          <Campo label="Estornado">{order.is_reverted ? 'Sim' : 'Não'}</Campo>
          <Campo label="Vendedor">{order.seller?.display_name}</Campo>
          <Campo label="Ciclo">{order.cycle}</Campo>
          <Campo label="Criado em">{fmtData(order.date_created)}</Campo>
          <Campo label="Atualizado em">{fmtData(order.date_updated)}</Campo>
        </section>

        <section style={section}>
          <h3 style={h3}>Sincronização</h3>
          <Campo label="Sincronizado em">{fmtData(order.sincronizado_em)}</Campo>
          <Campo label="Envio ao Conta Azul">{order.status_envio}</Campo>
        </section>
      </aside>
    </>
  );
}
