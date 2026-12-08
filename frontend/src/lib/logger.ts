type LogLevel = 'debug' | 'info' | 'warn' | 'error';

export interface LogEntry {
  id: number; ts: string; level: LogLevel;
  tag: string; message: string; data?: any;
}

let _id = 0;
let _logs: LogEntry[] = [];
const _listeners: ((logs: LogEntry[]) => void)[] = [];

export function subscribeLogs(fn: (logs: LogEntry[]) => void) {
  _listeners.push(fn); fn([..._logs]);
  return () => { const i = _listeners.indexOf(fn); if (i >= 0) _listeners.splice(i, 1); };
}

function _emit(entry: LogEntry) {
  _logs = [..._logs.slice(-199), entry];
  _listeners.forEach(fn => fn([..._logs]));
  const c = entry.level === 'error' ? console.error
          : entry.level === 'warn'  ? console.warn : console.log;
  c(`[${entry.tag}] ${entry.message}`, entry.data ?? '');
}

export const log = {
  debug: (tag: string, message: string, data?: any) => _emit({ id: ++_id, ts: new Date().toISOString(), level: 'debug', tag, message, data }),
  info:  (tag: string, message: string, data?: any) => _emit({ id: ++_id, ts: new Date().toISOString(), level: 'info',  tag, message, data }),
  warn:  (tag: string, message: string, data?: any) => _emit({ id: ++_id, ts: new Date().toISOString(), level: 'warn',  tag, message, data }),
  error: (tag: string, message: string, data?: any) => _emit({ id: ++_id, ts: new Date().toISOString(), level: 'error', tag, message, data }),
};
/** Request id curto, enviado em X-Request-ID e logado no front e no back (correlação). */
export function novoRid(): string {
  return (globalThis.crypto?.randomUUID?.() ?? Math.random().toString(16).slice(2)).replace(/-/g, '').slice(0, 8);
}
