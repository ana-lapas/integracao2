import axios from 'axios';
import { supabase } from './supabase';
import { log, novoRid } from './logger';
import { ENV } from './env';

// Metadados de log anexados a cada request (tipados, sem `as any`)
declare module 'axios' {
  interface InternalAxiosRequestConfig { _start?: number; _rid?: string }
}

const baseURL = ENV.API_URL;
export const api = axios.create({ baseURL });

api.interceptors.request.use(async (config) => {
  const { data } = await supabase.auth.getSession();
  if (data.session?.access_token) config.headers.Authorization = `Bearer ${data.session.access_token}`;
  const rid = novoRid();
  config.headers['X-Request-ID'] = rid;            // mesmo rid aparece no log do backend
  config._start = performance.now();
  config._rid = rid;
  log.info('API', `→ ${config.method?.toUpperCase()} ${config.url} rid=${rid}`, { params: config.params, body: config.data });
  return config;
});

api.interceptors.response.use(
  (res) => {
    const ms = Math.round(performance.now() - (res.config._start ?? performance.now()));
    log.info('API', `← ${res.status} ${res.config.url} (${ms}ms) rid=${res.config._rid}`);
    return res;
  },
  (err) => {
    const ms = Math.round(performance.now() - (err.config?._start ?? performance.now()));
    log.error('API', `← ${err.response?.status ?? 'NETWORK'} ${err.config?.url} (${ms}ms) rid=${err.config?._rid}`, err.response?.data ?? err.message);
    return Promise.reject(err);
  }
);