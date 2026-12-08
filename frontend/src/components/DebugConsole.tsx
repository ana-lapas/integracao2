import { useEffect, useState } from 'react';
import { subscribeLogs } from '../lib/logger';
import type {LogEntry} from '../lib/logger';

export function DebugConsole() {
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [open, setOpen] = useState(false);
  useEffect(() => subscribeLogs(setLogs), []);

  if (!open) return (
    <button onClick={() => setOpen(true)}
            style={{ position: 'fixed', bottom: 16, right: 16, padding: 8, background: '#333', color: '#fff', border: 0, borderRadius: 4, cursor: 'pointer', zIndex: 9999 }}>
      🐞 Logs ({logs.length})
    </button>
  );

  return (
    <div style={{ position: 'fixed', bottom: 0, right: 0, width: 600, maxHeight: 400, background: '#111', color: '#eee', padding: 12, overflowY: 'auto', fontSize: 12, fontFamily: 'monospace', zIndex: 9999 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 8 }}>
        <strong>🐞 Console de logs</strong>
        <button onClick={() => setOpen(false)} style={{ background: 'transparent', color: '#eee', border: 0, cursor: 'pointer' }}>✕</button>
      </div>
      {logs.map(l => (
        <div key={l.id} style={{ color: l.level === 'error' ? '#ff6b6b' : l.level === 'warn' ? '#feca57' : '#7ed6df', marginBottom: 2 }}>
          <span style={{ color: '#888' }}>{new Date(l.ts).toLocaleTimeString('pt-BR')}</span>{' '}
          <span style={{ color: '#aaa' }}>[{l.tag}]</span> {l.message}
          {l.data != null && <span style={{ color: '#666' }}> {JSON.stringify(l.data).slice(0, 200)}</span>}
        </div>
      ))}
    </div>
  );
}