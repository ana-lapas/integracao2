-- ⚠️ NÃO RODAR AGORA. Só no dia de trocar a conta de TESTE pela de PRODUÇÃO
-- (CONTA_AZUL_ENV=production), com o sync parado.
--
-- Devolve a PENDENTE_ENVIO tudo o que foi enviado à conta de teste, para ser enviado de
-- verdade. Guarda antes uma cópia. Mantém pagamentos ignorados e as identidades.
-- Sem isto, o backend em produção se recusa a enviar (trava de ambiente).
BEGIN;

CREATE TABLE public.backup_envio_teste_orders AS
    SELECT eskolare_uid, order_number, status_envio, mensagem_erro, tentativas_envio, conta_azul_receita_id,
           conta_azul_parcela_id, conta_azul_descricao_enviada, conta_azul_parcelas, conta_azul_ambiente
    FROM public.eskolare_orders WHERE conta_azul_ambiente = 'development';
CREATE TABLE public.backup_envio_teste_payments AS
    SELECT eskolare_uid, code, status_envio, mensagem_erro, tentativas_envio, conta_azul_baixa_id, conta_azul_ambiente
    FROM public.eskolare_payments WHERE conta_azul_ambiente = 'development';
ALTER TABLE public.backup_envio_teste_orders   ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.backup_envio_teste_payments ENABLE ROW LEVEL SECURITY;

UPDATE public.eskolare_orders
SET status_envio = 'PENDENTE_ENVIO', mensagem_erro = NULL, tentativas_envio = 0, conta_azul_receita_id = NULL,
    conta_azul_parcela_id = NULL, conta_azul_descricao_enviada = NULL, conta_azul_parcelas = '[]'::jsonb,
    conta_azul_ambiente = NULL
WHERE conta_azul_ambiente = 'development';

UPDATE public.eskolare_payments
SET status_envio = CASE WHEN status_envio = 'IGNORADO' THEN 'IGNORADO' ELSE 'PENDENTE_ENVIO' END,
    mensagem_erro = NULL, tentativas_envio = 0, conta_azul_baixa_id = NULL, conta_azul_ambiente = NULL
WHERE conta_azul_ambiente = 'development';

-- Baixas feitas na conta de teste: a parcela de produção será outra
CREATE TABLE public.backup_envio_teste_batches AS
    SELECT id, eskolare_uid, installment, conta_azul_parcela_id, conta_azul_baixa_id, status_envio, mensagem_erro
    FROM public.eskolare_batches WHERE conta_azul_ambiente = 'development';
ALTER TABLE public.backup_envio_teste_batches ENABLE ROW LEVEL SECURITY;
UPDATE public.eskolare_batches
SET conta_azul_parcela_id = NULL, conta_azul_baixa_id = NULL, conta_azul_ambiente = NULL,
    status_envio = 'PENDENTE_ENVIO', mensagem_erro = NULL
WHERE conta_azul_ambiente = 'development';
DELETE FROM public.outbox_jobs WHERE ambiente = 'development';

COMMIT;

-- Conferência (esperado: 0, 0 e 0)
SELECT (SELECT COUNT(*) FROM public.eskolare_batches WHERE conta_azul_ambiente = 'development') AS baixas_teste,
        (SELECT COUNT(*) FROM public.eskolare_orders   WHERE conta_azul_ambiente = 'development') AS orders_teste,
       (SELECT COUNT(*) FROM public.eskolare_payments WHERE conta_azul_ambiente = 'development') AS payments_teste;
