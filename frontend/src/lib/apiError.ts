import { isAxiosError } from 'axios';

/** Mensagem do FastAPI (`detail`) quando houver; senão, a do próprio erro. */
export function mensagemErro(e: unknown): string {
  if (isAxiosError(e) && typeof e.response?.data?.detail === 'string') return e.response.data.detail;
  return e instanceof Error ? e.message : 'Erro inesperado';
}
