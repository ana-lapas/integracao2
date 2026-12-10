// App.tsx
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { useAuth } from './hooks/useAuth';
import { LoginPage } from './pages/Login';
import { DashboardPage } from './pages/Dashboard';
import { CustomersPage } from './pages/Customers';
import { IdentitiesPage } from './pages/Identities';
import { OrdersPage } from './pages/Orders';
import { PaymentsPage } from './pages/Payments';
import { ProductsPage } from './pages/Products';
import { SettingsPage } from './pages/Settings';
import { Toaster } from 'sonner';
import { NavBar } from './components/NavBar';
import { DebugConsole } from './components/DebugConsole';

const qc = new QueryClient({
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false, staleTime: 30_000 } },
});

function ProtectedRoute({ children }: { children: React.ReactNode }) {
  const { user, loading } = useAuth();
  if (loading) return <p className="p-6">Carregando…</p>;
  if (!user) return <Navigate to="/login" replace />;
  return <div className="min-h-screen bg-slate-50"><NavBar /><main>{children}</main></div>;
}

export default function App() {
  return (
    <QueryClientProvider client={qc}>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/dashboard" element={<ProtectedRoute><DashboardPage /></ProtectedRoute>} />
          <Route path="/customers" element={<ProtectedRoute><CustomersPage /></ProtectedRoute>} />
          <Route path="/identities" element={<ProtectedRoute><IdentitiesPage /></ProtectedRoute>} />
          <Route path="/orders" element={<ProtectedRoute><OrdersPage /></ProtectedRoute>} />
          <Route path="/payments" element={<ProtectedRoute><PaymentsPage /></ProtectedRoute>} />
          <Route path="/products" element={<ProtectedRoute><ProductsPage /></ProtectedRoute>} />
          <Route path="/settings" element={<ProtectedRoute><SettingsPage /></ProtectedRoute>} />
          <Route path="*" element={<Navigate to="/dashboard" replace />} />
        </Routes>
        <DebugConsole />
        <Toaster position="top-right" richColors closeButton duration={6000} containerAriaLabel="Notificações" />
      </BrowserRouter>
    </QueryClientProvider>
  );
}