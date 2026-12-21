import { Badge, EnvioBadge, Painel } from './ui';
import { ui } from '../lib/estilos';
import type { Tom } from '../lib/tons';
import type { EskolareOrder, Money, OrderGroup } from '../types';
import { fmtBRL, fmtCPF, fmtData, statusLabel, statusTom } from '../lib/orderStatus';

const nomeAluno = (g: OrderGroup) => {
  const s = g.enrollment?.student;
  return [s?.first_name, s?.last_name].filter(Boolean).join(' ') || '—';
};


/** Alunos e produtos de um pedido (groups). Usado no detalhe do pedido e no painel da conciliação. */
export function ItensPedido({ groups }: { groups: OrderGroup[] }) {
  return (
    <>
      <section className={ui.secao}>
        <h3 className={ui.h3}>Alunos ({groups.length})</h3>
        {groups.length === 0 && <p className="text-[13px]">—</p>}
        {groups.map(g => (
          <Campo key={g.uid} label={nomeAluno(g)}>
            {g.enrollment?.showcase?.grade ?? '—'}{g.enrollment?.showcase?.parent_grade ? ` (${g.enrollment.showcase.parent_grade})` : ''}
          </Campo>
        ))}
      </section>

      <section className={ui.secao}>
        <h3 className={ui.h3}>Produtos</h3>
        <div className={ui.tabelaBoxSimples}><table className={ui.tabela}>
          <thead><tr><th className={ui.thSimples}>Produto</th><th className={ui.thSimples}>Qtd</th><th className={ui.thSimples}>Unitário</th><th className={ui.thSimples}>Aluno</th></tr></thead>
          <tbody>
            {groups.flatMap(g => (g.lines ?? []).map(l => (
              <tr key={l.uid}>
                <td className={ui.td}>{l.product?.title ?? '—'}</td>
                <td className={ui.td}>{l.quantity}</td>
                <td className={ui.td}>{fmtBRL(l.selling_price)}</td>
                <td className={ui.td}>{nomeAluno(g)}</td>
              </tr>
            )))}
          </tbody>
        </table></div>
      </section>
    </>
  );
}

export function Campo({ label, children }: { label: string; children: React.ReactNode }) {
  return <div className="mb-1 text-[13px] tabular-nums"><span className="text-slate-500">{label}:</span> {children ?? '—'}</div>;
}

/** Badge de status. Padrão: mapa de status de orders; `label`/`tom` permitem outros mapas (ex.: payments). */
export function StatusBadge({ status, label, tom }: { status: string; label?: string; tom?: Tom }) {
  return <Badge tom={tom ?? statusTom(status)}>{label ?? statusLabel(status)}</Badge>;
}

/** Drawer lateral com o detalhe completo de uma order (dados já carregados na listagem). */
export function OrderDetails({ order, onClose }: { order: EskolareOrder; onClose: () => void }) {
  const groups = order.groups ?? [];
  const breakdown: [string, Money][] = [
    ['Subtotal', order.subtotal_price], ['Desconto', order.discount_amount], ['Juros', order.interest_amount],
    ['Taxa', order.tax_amount], ['Acréscimo', order.addition_amount],
  ];

  return (
    <Painel titulo={<>Pedido {order.order_number}</>} rotulo={`Pedido ${order.order_number}`} onClose={onClose}>
        <div className="mb-4"><StatusBadge status={order.status} /></div>

        <section className={ui.secao}>
          <h3 className={ui.h3}>Cliente</h3>
          <Campo label="Nome">{order.customer_name}</Campo>
          <Campo label="E-mail">{order.customer_email}</Campo>
          <Campo label="CPF">{fmtCPF(order.customer_cpf)}</Campo>
          <Campo label="Telefone">{order.customer_phone}</Campo>
        </section>

        <ItensPedido groups={groups} />

        <section className={ui.secao}>
          <h3 className={ui.h3}>Pagamentos</h3>
          {(order.payments ?? []).length === 0 && <p className="text-[13px]">—</p>}
          {(order.payments ?? []).map(p => (
            <div key={p.uid} className="mb-2 text-[13px]">
              <strong>{p.payment_method?.name ?? p.payment_method?.group ?? '—'}</strong>
              {' · '}{p.installments ?? 1}× {fmtBRL(p.installment_amount)} = {fmtBRL(p.total)}
              {' · '}{p.status ?? '—'}{p.charge_status ? ` (${p.charge_status})` : ''}
              {' · '}autorizado em {fmtData(p.auth_date)}
            </div>
          ))}
        </section>

        <section className={ui.secao}>
          <h3 className={ui.h3}>Valores</h3>
          {breakdown.map(([k, v]) => <Campo key={k} label={k}>{fmtBRL(v)}</Campo>)}
          <div className="mt-1.5 text-sm font-semibold">Total: {fmtBRL(order.total)}</div>
        </section>

        {(order.tags ?? []).length > 0 && (
          <section className={ui.secao}>
            <h3 className={ui.h3}>Tags</h3>
            {(order.tags ?? []).map(t => (
              <span key={t} className="mr-1.5 rounded-full bg-slate-500/10 px-2 py-0.5 text-xs">{t}</span>
            ))}
          </section>
        )}

        <section className={ui.secao}>
          <h3 className={ui.h3}>Metadados</h3>
          <Campo label="Grupo">{order.order_group}</Campo>
          <Campo label="External ID">{order.external_id}</Campo>
          <Campo label="Tipo">{order.type}</Campo>
          <Campo label="Estornado">{order.is_reverted ? 'Sim' : 'Não'}</Campo>
          <Campo label="Vendedor">{order.seller?.display_name}</Campo>
          <Campo label="Ciclo">{order.cycle}</Campo>
          <Campo label="Criado em">{fmtData(order.date_created)}</Campo>
          <Campo label="Atualizado em">{fmtData(order.date_updated)}</Campo>
        </section>

        <section className={ui.secao}>
          <h3 className={ui.h3}>Sincronização</h3>
          <Campo label="Sincronizado em">{fmtData(order.sincronizado_em)}</Campo>
          <Campo label="Envio ao Conta Azul"><EnvioBadge status={order.status_envio} /></Campo>
        </section>
    </Painel>
  );
}
