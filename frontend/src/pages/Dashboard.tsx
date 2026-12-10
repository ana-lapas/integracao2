import { SyncButton } from '../components/SyncButton';
import { ContaAzulCard } from '../components/ContaAzulCard';
import { useSyncStreamMutation } from '../hooks/useSyncStreamMutation';
import { SYNC_CUSTOMERS_ENDPOINT } from './Customers';
import { SYNC_ORDERS_ENDPOINT } from './Orders';
import { SYNC_PAYMENTS_ENDPOINT } from './Payments';

const INVALIDATE_CUSTOMERS = ['customers'];
const INVALIDATE_ORDERS = ['orders'];
const INVALIDATE_PAYMENTS = ['payments'];

export function DashboardPage() {
  // Mesmos syncs das abas Clientes/Pedidos/Pagamentos (SSE com progresso) — não os endpoints bloqueantes
  const syncCustomers = useSyncStreamMutation(SYNC_CUSTOMERS_ENDPOINT, INVALIDATE_CUSTOMERS);
  const syncOrders = useSyncStreamMutation(SYNC_ORDERS_ENDPOINT, INVALIDATE_ORDERS);
  const syncPayments = useSyncStreamMutation(SYNC_PAYMENTS_ENDPOINT, INVALIDATE_PAYMENTS);

  return (
    <div style={{ padding: 24, fontFamily: 'system-ui' }}>
      <h1>📊 Dashboard</h1>

      <ContaAzulCard />

      <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'flex-start', gap: 16, marginTop: 24 }}>
        <SyncButton
          mutation={syncCustomers.mutation}
          progress={syncCustomers.progress}
          label="🔄 Sincronizar Clientes"
          successLabel={(d) => `${d.total} clientes, ${d.inseridos} inseridos, ${d.erros} erros (${d.duracao_s}s)`}
        />
        <SyncButton
          mutation={syncOrders.mutation}
          progress={syncOrders.progress}
          color="#28a745"
          label="🔄 Sincronizar Pedidos"
          successLabel={(d) => `${d.total} pedidos processados, ${d.inseridos} gravados, ${d.erros} erros (${d.duracao_s}s)`}
        />
        <SyncButton
          mutation={syncPayments.mutation}
          progress={syncPayments.progress}
          color="#6f42c1"
          label="🔄 Sincronizar Pagamentos"
          successLabel={(d) => `${d.total} pagamentos processados, ${d.inseridos} gravados, ${d.erros} erros (${d.duracao_s}s)`}
        />
      </div>
    </div>
  );
}
