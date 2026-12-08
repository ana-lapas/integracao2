import { createClient } from '@supabase/supabase-js';
import { ENV } from './env';
import { log } from './logger';

if (!ENV.SUPABASE_URL || !ENV.SUPABASE_ANON_KEY) {
  log.error('SUPABASE', 'env vars ausentes', ENV);
  throw new Error('Supabase env missing');
}

log.info('SUPABASE', 'Cliente inicializado', { url: ENV.SUPABASE_URL });
export const supabase = createClient(ENV.SUPABASE_URL, ENV.SUPABASE_ANON_KEY);