/**
 * Configuração de ambiente resolvida em RUNTIME (window.__ENV__) com
 * fallback para build-time (import.meta.env, útil em `npm run dev`).
 *
 * Por que runtime tem prioridade: permite trocar .env sem rebuild
 * do Docker, apenas reiniciar o container.
 */

interface RuntimeEnv {
  VITE_SUPABASE_URL?: string;
  VITE_SUPABASE_KEY?: string;
  VITE_API_URL?: string;
}

const runtime: RuntimeEnv = (window as any).__ENV__ ?? {};

export const ENV = {
  SUPABASE_URL:        runtime.VITE_SUPABASE_URL        ?? import.meta.env.VITE_SUPABASE_URL        ?? '',
  SUPABASE_ANON_KEY:   runtime.VITE_SUPABASE_KEY   ?? import.meta.env.VITE_SUPABASE_KEY   ?? '',
  API_URL:             runtime.VITE_API_URL             ?? import.meta.env.VITE_API_URL             ?? 'http://localhost:8000',
} as const;

// Fail-fast: se faltar algo crítico, loga no console mas não quebra o build
if (!ENV.SUPABASE_URL) console.error('[ENV] VITE_SUPABASE_URL ausente');
if (!ENV.SUPABASE_ANON_KEY) console.error('[ENV] VITE_SUPABASE_KEY ausente');