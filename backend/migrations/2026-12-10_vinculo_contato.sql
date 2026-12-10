-- Vínculo manual: cliente da Eskolare → contato do Conta Azul.
-- Rodar no SQL Editor do Supabase ANTES de publicar o backend novo.
-- Idempotente. Não apaga linhas (a tabela existente está vazia em 2026-12-10).
BEGIN;

-- 1) Produção: a tabela já existia com eskolare_customer_uid obrigatório, mas os
--    pedidos não trazem esse uid. A chave passa a ser o e-mail (ou o nome, sem e-mail).
ALTER TABLE public.eskolare_customer_contato_ca ALTER COLUMN eskolare_customer_uid DROP NOT NULL;
ALTER TABLE public.eskolare_customer_contato_ca
    ADD COLUMN IF NOT EXISTS chave                   TEXT NOT NULL,
    ADD COLUMN IF NOT EXISTS conta_azul_contato_nome TEXT,
    ADD COLUMN IF NOT EXISTS atualizado_em           TIMESTAMPTZ NOT NULL DEFAULT NOW();
CREATE UNIQUE INDEX IF NOT EXISTS uq_esk_contato_ca_chave
    ON public.eskolare_customer_contato_ca (chave);

-- 2) Teste: os IDs de contato mudam de uma conta do CA para outra
CREATE TABLE IF NOT EXISTS public.eskolare_customer_contato_ca_dev (
    id                      SERIAL PRIMARY KEY,
    eskolare_customer_uid   UUID UNIQUE,
    chave                   TEXT NOT NULL,
    conta_azul_contato_uuid TEXT NOT NULL,
    conta_azul_contato_nome TEXT,
    criado_em               TIMESTAMPTZ DEFAULT NOW(),
    atualizado_em           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_esk_contato_ca_dev_chave
    ON public.eskolare_customer_contato_ca_dev (chave);

-- 3) RLS: bloqueia a chave anon (o backend conecta como postgres)
ALTER TABLE public.eskolare_customer_contato_ca     ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.eskolare_customer_contato_ca_dev ENABLE ROW LEVEL SECURITY;

COMMIT;

-- Conferência (esperado: 2 linhas, uma por tabela, com tem_chave = true e rls = true)
SELECT c.relname AS tabela, c.relrowsecurity AS rls,
       EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attname = 'chave') AS tem_chave
FROM pg_class c
WHERE c.relnamespace = 'public'::regnamespace
  AND c.relname IN ('eskolare_customer_contato_ca', 'eskolare_customer_contato_ca_dev');
