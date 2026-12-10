import { CreditCard, Fingerprint, LayoutDashboard, ReceiptText, Settings, Tags, Users } from 'lucide-react';
import { NavLink } from 'react-router-dom';

const TABS = [
  { to: '/dashboard', label: 'Dashboard', icone: LayoutDashboard },
  { to: '/customers', label: 'Clientes', icone: Users },
  { to: '/identities', label: 'Identidades', icone: Fingerprint },
  { to: '/orders', label: 'Pedidos', icone: ReceiptText },
  { to: '/payments', label: 'Pagamentos', icone: CreditCard },
  { to: '/products', label: 'Produtos', icone: Tags },
  { to: '/settings', label: 'Configurações', icone: Settings },
];

/** Abas das páginas protegidas. */
export function NavBar() {
  return (
    <nav aria-label="Principal" className="flex flex-wrap gap-1 bg-white px-6 py-3 font-sans shadow-sm">
      {TABS.map(({ to, label, icone: Icone }) => (
        <NavLink key={to} to={to} className={({ isActive }) =>
          `inline-flex items-center gap-2 rounded-xl px-3 py-2 text-sm font-medium no-underline ${
            isActive ? 'bg-blue-50 text-blue-700' : 'text-slate-500 hover:bg-slate-100 hover:text-slate-700'}`}>
          <Icone size={16} aria-hidden />{label}
        </NavLink>
      ))}
    </nav>
  );
}
