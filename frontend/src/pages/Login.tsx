import { useState } from 'react';
import type { FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../hooks/useAuth';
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
    } catch (err: any) { setError(err.message ?? 'Erro'); }
    finally { setLoading(false); }
  }

  return (
    <div style={{ maxWidth: 400, margin: '80px auto', padding: 24, fontFamily: 'system-ui' }}>
      <h1>🔐 Conciliação Financeira</h1>
      <p>Acesso restrito</p>
      <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <label>E-mail
          <input type="email" value={email} onChange={e => setEmail(e.target.value)} required
                 style={{ width: '100%', padding: 8, marginTop: 4 }} />
        </label>
        <label>Senha
          <input type="password" value={password} onChange={e => setPassword(e.target.value)} required
                 style={{ width: '100%', padding: 8, marginTop: 4 }} />
        </label>
        <button type="submit" disabled={loading}
                style={{ padding: 10, background: '#1f4e79', color: 'white', border: 0, borderRadius: 4, cursor: 'pointer' }}>
          {loading ? 'Entrando...' : 'Entrar'}
        </button>
        {error && <div style={{ color: 'red' }}>❌ {error}</div>}
      </form>
    </div>
  );
}