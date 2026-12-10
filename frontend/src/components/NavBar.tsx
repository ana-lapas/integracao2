import { NavLink } from 'react-router-dom';

const TABS = [
  { to: '/dashboard', label: '📊 Dashboard' },
  { to: '/customers', label: '👥 Clientes' },
  { to: '/orders', label: '🧾 Pedidos' },
  { to: '/payments', label: '💳 Pagamentos' },
  { to: '/products', label: '🏷️ Produtos' },
  { to: '/settings', label: '⚙️ Configurações' },
];

/** Abas das páginas protegidas. */
export function NavBar() {
  return (
    <nav style={{ display: 'flex', gap: 16, padding: '12px 24px', borderBottom: '1px solid #ddd', fontFamily: 'system-ui' }}>
      {TABS.map(({ to, label }) => (
        <NavLink key={to} to={to}
          style={({ isActive }) => ({ textDecoration: 'none', color: isActive ? '#1f4e79' : '#555', fontWeight: isActive ? 600 : 400 })}>
          {label}
        </NavLink>
      ))}
    </nav>
  );
}
