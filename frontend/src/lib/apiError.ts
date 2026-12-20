import { isAxiosError } from 'axios';

/** Mensagem do FastAPI (`detail`) quando houver; sem resposta (rede, CORS, servidor fora), uma frase clara. */
export function mensagemErro(e: unknown): string {
  if (isAxiosError(e)) {
    if (typeof e.response?.data?.detail === 'string') return e.response.data.detail;
    if (!e.response) return 'Não foi possível conectar ao servidor. Tente novamente.';
  }
  return e instanceof Error ? e.message : 'Erro inesperado';
}
