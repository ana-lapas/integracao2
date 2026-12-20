// App.tsx
import { BrowserRouter, Navigate, Outlet, Route, Routes, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { useAuth } from './hooks/useAuth';
import { useContaAzulStatus } from './hooks/useContaAzulStatus';
import { LoginPage } from './pages/Login';
import { DashboardPage } from './pages/Dashboard';
import { CustomersPage } from './pages/Customers';
import { IdentitiesPage } from './pages/Identities';
import { OrdersPage } from './pages/Orders';
import { PaymentsPage } from './pages/Payments';
import { ConciliacaoPage } from './pages/Conciliacao';
import { ProductsPage } from './pages/Products';
import { SettingsPage } from './pages/Settings';
import { Toaster } from 'sonner';
import { Topo } from './components/Topo';
import { DebugConsole } from './components/DebugConsole';

const qc = new QueryClient({
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false, staleTime: 30_000 } },
});

/** Páginas protegidas. Layout único: o topo permanece montado e só o conteúdo troca, com transição. */
function Layout() {
  const { user, loading } = useAuth();
  if (loading) return <p role="status" className="p-6 text-sm text-slate-500">Abrindo a Conciliação…</p>;
  if (!user) return <Navigate to="/login" replace />;
  return <Paginas />;
}

/** Separado do Layout: só consulta o status com o usuário logado. */
function Paginas() {
  const { pathname } = useLocation();
  const simulacao = useContaAzulStatus().data?.dry_run ?? false;
  return (
    <div className="min-h-screen bg-slate-50" style={{ '--topo': simulacao ? '5.5rem' : '3.5rem' } as React.CSSProperties}>
      <Topo simulacao={simulacao} />
      <main key={pathname} className="animate-pagina"><Outlet /></main>
    </div>
  );
}

export default function App() {
  return (
    <QueryClientProvider client={qc}>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route element={<Layout />}>
            <Route path="/dashboard" element={<DashboardPage />} />
            <Route path="/customers" element={<CustomersPage />} />
            <Route path="/identities" element={<IdentitiesPage />} />
            <Route path="/orders" element={<OrdersPage />} />
            <Route path="/payments" element={<PaymentsPage />} />
            <Route path="/conciliacao" element={<ConciliacaoPage />} />
            <Route path="/products" element={<ProductsPage />} />
            <Route path="/settings" element={<SettingsPage />} />
          </Route>
          <Route path="*" element={<Navigate to="/dashboard" replace />} />
        </Routes>
        <DebugConsole />
        <Toaster position="top-right" richColors closeButton duration={6000} containerAriaLabel="Notificações" />
      </BrowserRouter>
    </QueryClientProvider>
  );
}