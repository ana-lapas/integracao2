import { Link } from 'react-router-dom';
import { Campo, StatusBadge } from '../OrderDetails';
import { Painel } from '../ui';
import { useContextoPagamento } from '../../hooks/useConciliacao';
import { mensagemErro } from '../../lib/apiError';
import { ui } from '../../lib/estilos';
import { fmtBRL, fmtData } from '../../lib/orderStatus';
import { paymentStatusLabel, paymentStatusTom } from '../../lib/paymentStatus';

const fmtCpf = (cpf: string | null) => {
  const d = (cpf ?? '').replace(/\D/g, '');
  return d.length === 11 ? `${d.slice(0, 3)}.${d.slice(3, 6)}.${d.slice(6, 9)}-${d.slice(9)}` : cpf;
};

/** Painel do pagamento: o contexto que não se repete nas linhas (cliente, forma, datas, divergência). */
export function PagamentoPainel({ code, onClose }: { code: string; onClose: () => void }) {
  const ctx = useContextoPagamento(code);
  const c = ctx.data;
  const divergencia = Number(c?.divergencia_valor ?? 0);
  const diverge = Math.abs(divergencia) > 0.01;   // 1 centavo é arredondamento da Eskolare

  return (
    <Painel titulo={<span className="font-mono">{code}</span>} rotulo={`Pagamento ${code}`} onClose={onClose}>
      {ctx.isLoading && <p className="text-sm text-slate-500">Buscando o pagamento…</p>}
      {ctx.isError && <p className={ui.erro}>{mensagemErro(ctx.error)}</p>}
      {c && (
        <>
          <div className="mb-4"><StatusBadge status={c.status} label={paymentStatusLabel(c.status)} tom={paymentStatusTom(c.status)} /></div>

          <section className={ui.secao}>
            <h3 className={ui.h3}>Cliente</h3>
            <Campo label="Nome">{c.customer_name}</Campo>
            <Campo label="CPF">{fmtCpf(c.customer_cpf)}</Campo>
            <Campo label="Pedido">
              {c.order_number ?? '—'}
              {c.order_number && <> · <Link to={`/orders?search=${encodeURIComponent(c.order_number)}`} onClick={onClose}>Ver pedido</Link></>}
            </Campo>
          </section>

          <section className={ui.secao}>
            <h3 className={ui.h3}>Pagamento</h3>
            <Campo label="Forma">{c.payment_method?.name}</Campo>
            <Campo label="Pago em">{fmtData(c.date_paid)}</Campo>
            <Campo label="Vencimento">{fmtData(c.due_date)}</Campo>
            <Campo label="Parcelas">{c.installments ?? 1} no pagamento · {c.n_parcelas} na Eskolare</Campo>
          </section>

          <section className={ui.secao}>
            <h3 className={ui.h3}>Conciliação</h3>
            <Campo label="Total do pagamento">{fmtBRL(c.amount)}</Campo>
            <Campo label="Soma das parcelas (bruto)">{fmtBRL(c.soma_bruto)}</Campo>
            <Campo label="Soma das parcelas (líquido)">{fmtBRL(c.soma_liquido)}</Campo>
            <div className={`mt-2 rounded-lg px-3 py-2 text-sm ${ui.num} ${diverge ? 'bg-red-50 text-red-800' : 'bg-emerald-50 text-emerald-800'}`}>
              Divergência (soma − total): <strong>{fmtBRL(divergencia)}</strong>
              {!diverge && ' · bate'}
            </div>
          </section>
        </>
      )}
    </Painel>
  );
}
