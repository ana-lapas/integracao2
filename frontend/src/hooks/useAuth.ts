import { useEffect, useState } from 'react';
import type { Session, User } from '@supabase/supabase-js'
import { supabase } from '../lib/supabase';
import { log } from '../lib/logger';

interface AuthState { user: User | null; session: Session | null; loading: boolean; }

export function useAuth() {
  const [state, setState] = useState<AuthState>({ user: null, session: null, loading: true });

  useEffect(() => {
    let ativo = true;   // evita setState após desmontar (StrictMode monta 2×)

    // Sessão salva inválida (ex.: refresh token recusado após troca de chave):
    // limpa só o localStorage e trata como deslogado → ProtectedRoute manda p/ /login.
    // Sem isso, `loading` ficava true para sempre ("Carregando…" infinito).
    const sessaoInvalida = (motivo: unknown) => {
      log.error('AUTH', 'Erro ao ler sessão', motivo);
      void supabase.auth.signOut({ scope: 'local' });
      if (ativo) setState({ user: null, session: null, loading: false });
    };

    log.info('AUTH', 'Verificando sessão existente');
    supabase.auth.getSession()
      .then(({ data, error }) => {
        if (error) return sessaoInvalida(error);
        if (data.session) log.info('AUTH', 'Sessão ativa', { email: data.session.user.email });
        else log.info('AUTH', 'Sem sessão ativa');
        if (ativo) setState({ user: data.session?.user ?? null, session: data.session, loading: false });
      })
      .catch(sessaoInvalida);

    const { data: sub } = supabase.auth.onAuthStateChange((event, session) => {
      log.info('AUTH', `Evento: ${event}`, { email: session?.user.email });
      if (ativo) setState({ user: session?.user ?? null, session, loading: false });
    });
    return () => { ativo = false; sub.subscription.unsubscribe(); };
  }, []);

  async function signIn(email: string, password: string) {
    log.info('AUTH', 'Tentando login', { email });
    const { data, error } = await supabase.auth.signInWithPassword({ email, password });
    if (error) { log.error('AUTH', 'Login falhou', error.message); throw error; }
    log.info('AUTH', 'Login OK', { email: data.user?.email });
    return data;
  }

  async function signOut() {
    log.info('AUTH', 'Logout');
    await supabase.auth.signOut();
  }

  return { ...state, signIn, signOut };
}