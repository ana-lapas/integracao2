// hooks/useSkolareSyncStream.ts
import { useEffect, useRef } from 'react';
import { supabase } from '../lib/supabase';
import { ENV } from '../lib/env';
import { log, novoRid } from '../lib/logger';
import type { SyncProgress, SyncStreamDone, SyncStreamEvent } from '../types';

/**
 * Dispara um sync via SSE (POST) e reporta o progresso.
 *
 * Usa `fetch` (não axios) porque precisa ler o ReadableStream incrementalmente;
 * EventSource não serve: não suporta POST nem header Authorization.
 *
 * `start(body?)` envia `body` como JSON (se houver) e retorna uma Promise que resolve com o evento `done` e rejeita em
 * erro HTTP/rede ou evento `error` — dá para usar direto como `mutationFn`.
 *
 * @param endpoint    Ex: '/api/v1/eskolare/sync/customers/stream'
 * @param onProgress  Chamado a cada página: { atual: total_so_far, total: total_estimado }
 * @param onDone      Chamado com o payload final
 */
export function useEskolareSyncStream(
  endpoint: string,
  onProgress: (p: SyncProgress) => void,
  onDone?: (payload: SyncStreamDone) => void,
) {
  const abortRef = useRef<AbortController | null>(null);

  // Cancela o stream se o componente desmontar no meio do sync
  useEffect(() => () => abortRef.current?.abort(), []);

  async function start(body?: unknown): Promise<SyncStreamDone> {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    const { data: { session } } = await supabase.auth.getSession();
    if (!session) throw new Error('Sessão expirada. Faça login novamente.');

    const rid = novoRid();
    const t0 = performance.now();
    const ms = () => Math.round(performance.now() - t0);
    log.info('SYNC', `→ POST ${endpoint} (stream) rid=${rid}`);
    let response: Response;
    try {
      response = await fetch(`${ENV.API_URL}${endpoint}`, {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${session.access_token}`, Accept: 'text/event-stream', 'X-Request-ID': rid,
          ...(body !== undefined && { 'Content-Type': 'application/json' }),
        },
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: controller.signal,
      });
    } catch (e) {
      log.error('SYNC', `← NETWORK (${ms()}ms) rid=${rid}`, e instanceof Error ? e.message : e);
      throw e;
    }
    if (!response.ok || !response.body) {
      log.error('SYNC', `← ${response.status} (${ms()}ms) rid=${rid}`, await response.text().catch(() => ''));
      throw new Error(`Falha no sync (HTTP ${response.status})`);
    }
    log.info('SYNC', `← ${response.status} stream aberto (${ms()}ms) rid=${rid}`);

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const chunks = buffer.split('\n\n');
      buffer = chunks.pop() ?? '';              // último pedaço pode estar incompleto
      for (const chunk of chunks) {
        if (!chunk.startsWith('data: ')) continue;
        const ev = JSON.parse(chunk.slice(6)) as SyncStreamEvent;
        switch (ev.status) {
          case 'starting':
            log.info('SYNC', `Servidor iniciando sync (${ms()}ms)`);
            break;
          case 'started':
            log.info('SYNC', `API Eskolare informou ${ev.total_estimado} registros (${ms()}ms)`);
            onProgress({ atual: 0, total: ev.total_estimado });
            break;
          case 'progress':
            log.info('SYNC', `Página ${ev.page}: ${ev.total_so_far}/${ev.total_estimado} (${ev.inseridos} ok, ${ev.erros} erros) (${ms()}ms)`);
            onProgress({ atual: ev.total_so_far, total: ev.total_estimado });
            break;
          case 'done':
            log.info('SYNC', `Concluído em ${ms()}ms rid=${rid}`, ev);
            onDone?.(ev);
            return ev;
          case 'error':
            log.error('SYNC', `Erro no servidor rid=${rid}`, ev.message);
            throw new Error(ev.message);
        }
      }
    }
    log.error('SYNC', `Conexão encerrada sem evento 'done' (${ms()}ms) rid=${rid}`);
    throw new Error('Conexão encerrada antes do fim do sync');
  }

  function cancel() { abortRef.current?.abort(); }

  return { start, cancel };
}
