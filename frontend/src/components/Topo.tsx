import { CreditCard, Fingerprint, FlaskConical, LayoutDashboard, ReceiptText, Scale, Settings, Tags, Unplug, Users } from 'lucide-react';
import { useEffect, useRef } from 'react';
import { Link, NavLink, useLocation } from 'react-router-dom';
import { useContaAzulStatus } from '../hooks/useContaAzulStatus';

const TABS = [
  { to: '/dashboard', label: 'Dashboard', icone: LayoutDashboard },
  { to: '/customers', label: 'Clientes', icone: Users },
  { to: '/identities', label: 'Identidades', icone: Fingerprint },
  { to: '/orders', label: 'Pedidos', icone: ReceiptText },
  { to: '/payments', label: 'Pagamentos', icone: CreditCard },
  { to: '/conciliacao', label: 'Conciliação', icone: Scale },
  { to: '/products', label: 'Produtos', icone: Tags },
  { to: '/settings', label: 'Configurações', icone: Settings },
];

/** Marca: os três sistemas ligados, na ordem do fluxo e com as cores de lib/sistemas.ts. */
export function Marca({ soIcone = '' }: { soIcone?: string }) {
  return (
    <span className="inline-flex items-center gap-2 font-semibold tracking-tight whitespace-nowrap text-slate-800">
      <svg width="44" height="12" viewBox="0 0 44 12" aria-hidden className="shrink-0">
        <path d="M6 6h32" className="stroke-slate-400" strokeWidth="1.5" />
        <circle cx="6" cy="6" r="4.5" className="fill-blue-600" />
        <circle cx="22" cy="6" r="4.5" className="fill-violet-600" />
        <circle cx="38" cy="6" r="4.5" className="fill-emerald-600" />
      </svg>
      <span className={soIcone}>Conciliação</span>
    </span>
  );
}

const selo = 'inline-flex shrink-0 items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium whitespace-nowrap no-underline transition-colors duration-150';

/** Em qual conta os envios gravam, visível em todas as telas. Em simulação, quem avisa é a faixa. */
function Ambiente() {
  const s = useContaAzulStatus().data;
  if (!s || s.dry_run) return null;
  if (!s.conectado) {
    return <Link to="/settings" className={`${selo} bg-slate-100 text-slate-600 hover:bg-slate-200`}><Unplug size={13} aria-hidden /><span className="max-md:hidden">Conta Azul</span> desconectado</Link>;
  }
  return s.ambiente === 'production'
    ? <Link to="/settings" title="Os envios gravam na conta oficial da escola" className={`${selo} bg-red-600 text-white hover:bg-red-700`}>
        <span aria-hidden className="size-1.5 animate-pulse rounded-full bg-white" />Produção<span className="max-md:hidden">· envio real</span>
      </Link>
    : <Link to="/settings" title="Os envios gravam na conta de teste do Conta Azul" className={`${selo} bg-slate-100 text-slate-600 hover:bg-slate-200`}>
        <span aria-hidden className="size-1.5 rounded-full bg-emerald-500" />Conta de teste<span className="max-md:hidden">· envio real</span>
      </Link>;
}

/** Topo fixo: marca, abas e ambiente. Alturas fixas: o cabeçalho das tabelas para logo abaixo (--topo). */
export function Topo({ simulacao }: { simulacao: boolean }) {
  const { pathname } = useLocation();
  const abas = useRef<HTMLElement>(null);
  const comSelo = !!useContaAzulStatus().data;   // o selo de ambiente estreita as abas ao aparecer
  // Telas estreitas: as abas rolam de lado; mantém a ativa à vista
  useEffect(() => {
    const nav = abas.current, ativa = nav?.querySelector<HTMLElement>('[aria-current=page]');
    if (nav && ativa) nav.scrollTo({ left: ativa.offsetLeft - nav.offsetLeft - (nav.clientWidth - ativa.offsetWidth) / 2 });
  }, [pathname, comSelo]);

  return (
    <div className="sticky top-0 z-[700] font-sans">
      {simulacao && (
        <div role="status" className="flex h-8 items-center justify-center gap-2 overflow-hidden bg-amber-300 px-4 text-[13px] font-medium whitespace-nowrap text-amber-950">
          <FlaskConical size={14} aria-hidden /><strong className="font-semibold">Modo simulação</strong>
          <span className="max-sm:hidden">nada é gravado no Conta Azul</span>
        </div>
      )}
      <div className="flex h-14 items-center gap-6 bg-white/90 px-6 max-md:gap-3 max-md:px-4 shadow-sm backdrop-blur">
        <Link to="/dashboard" aria-label="Conciliação: ir para o Dashboard" className="no-underline"><Marca soIcone="max-lg:hidden" /></Link>
        <nav ref={abas} aria-label="Principal" className="flex h-full min-w-0 flex-1 gap-1 overflow-x-auto overflow-y-hidden [scrollbar-width:none]">
          {TABS.map(({ to, label, icone: Icone }) => (
            <NavLink key={to} to={to} aria-label={label} title={label} className={({ isActive }) =>
              `relative inline-flex h-full items-center gap-2 px-3 text-sm font-medium whitespace-nowrap no-underline transition-colors duration-150
               after:absolute after:inset-x-3 after:bottom-0 after:h-0.5 after:rounded-full after:bg-slate-800 after:transition-transform after:duration-200
               focus-visible:ring-2 focus-visible:ring-blue-400 focus-visible:outline-none focus-visible:ring-inset ${
                isActive ? 'text-slate-900 after:scale-x-100' : 'text-slate-500 after:scale-x-0 hover:text-slate-800'}`}>
              {({ isActive }) => <><Icone size={16} aria-hidden /><span className={isActive ? '' : 'max-md:hidden'}>{label}</span></>}
            </NavLink>
          ))}
        </nav>
        <Ambiente />
      </div>
    </div>
  );
}
