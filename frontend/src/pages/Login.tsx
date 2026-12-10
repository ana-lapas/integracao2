import { useState } from 'react';
import type { FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { LockKeyhole } from 'lucide-react';
import { Botao } from '../components/ui';
import { useAuth } from '../hooks/useAuth';
import { mensagemErro } from '../lib/apiError';
import { ui } from '../lib/estilos';
import { log } from '../lib/logger';

export function LoginPage() {
  const { signIn, user } = useAuth();
  const navigate = useNavigate();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (user) { log.info('LOGIN', 'Já autenticado, redirecionando'); navigate('/dashboard', { replace: true }); }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault(); setError(null); setLoading(true);
    log.info('LOGIN', 'Submit do formulário', { email });
    try {
      await signIn(email, password);
      log.info('LOGIN', 'Redirecionando para /dashboard');
      navigate('/dashboard', { replace: true });
    } catch (err) { setError(mensagemErro(err)); }
    finally { setLoading(false); }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-50 p-6 font-sans text-slate-800">
      <div className={`${ui.card} w-full max-w-sm p-8!`}>
        <h1 className="m-0 flex items-center gap-2 text-xl font-semibold"><LockKeyhole size={20} className="text-slate-400" aria-hidden />Conciliação Financeira</h1>
        <p className={ui.texto}>Acesso restrito</p>
        <form onSubmit={handleSubmit} className="flex flex-col gap-4">
          <label className="text-sm font-medium">E-mail
            <input type="email" autoComplete="username" value={email} onChange={e => setEmail(e.target.value)} required className={`${ui.input} mt-1 w-full`} />
          </label>
          <label className="text-sm font-medium">Senha
            <input type="password" autoComplete="current-password" value={password} onChange={e => setPassword(e.target.value)} required className={`${ui.input} mt-1 w-full`} />
          </label>
          <Botao type="submit" tom="azul" disabled={loading}>{loading ? 'Entrando…' : 'Entrar'}</Botao>
          {error && <div role="alert" className={ui.erro}>{error}</div>}
        </form>
      </div>
    </div>
  );
}
