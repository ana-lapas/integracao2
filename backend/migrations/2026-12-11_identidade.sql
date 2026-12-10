-- Identidade única das pessoas (Eskolare + Sophia → 1 contato no Conta Azul)
-- e registro da conta (teste/produção) em que cada envio foi feito.
-- Rodar no SQL Editor do Supabase ANTES de publicar o backend novo.
-- Idempotente. Não apaga nem altera linhas existentes.
BEGIN;

-- 1) Pessoa confirmada pelo usuário
CREATE TABLE IF NOT EXISTS public.identidade (
    id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    nome           TEXT NOT NULL CHECK (nome <> ''),
    cpf            VARCHAR(11) CHECK (cpf ~ '^[0-9]{11}$'),
    emails         TEXT[] NOT NULL DEFAULT '{}',
    confirmado_por TEXT,
    criado_em      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    atualizado_em  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
-- O Conta Azul não aceita 2 contatos com o mesmo CPF
CREATE UNIQUE INDEX IF NOT EXISTS uq_identidade_cpf ON public.identidade (cpf) WHERE cpf IS NOT NULL;

-- 2) Registros que formam a pessoa. A PK garante: cada registro em 1 só identidade
CREATE TABLE IF NOT EXISTS public.identidade_membro (
    origem        VARCHAR(20) NOT NULL CHECK (origem IN ('eskolare', 'sophia')),
    chave         TEXT NOT NULL,       -- eskolare_customers.eskolare_uid ou student_responsible.sophia_id
    identidade_id UUID NOT NULL REFERENCES public.identidade (id) ON DELETE CASCADE,
    PRIMARY KEY (origem, chave)
);
CREATE INDEX IF NOT EXISTS idx_identidade_membro_id ON public.identidade_membro (identidade_id);

-- 3) Contato no Conta Azul: os IDs mudam de uma conta para outra → 1 tabela por ambiente
CREATE TABLE IF NOT EXISTS public.identidade_contato_ca (
    identidade_id UUID PRIMARY KEY REFERENCES public.identidade (id) ON DELETE CASCADE,
    modo          VARCHAR(10) NOT NULL DEFAULT 'auto' CHECK (modo IN ('auto', 'usar', 'criar')),
    contato_uuid  TEXT,
    contato_nome  TEXT,
    completado_em TIMESTAMPTZ,          -- CPF/e-mails que faltavam já foram gravados no CA
    atualizado_em TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS public.identidade_contato_ca_dev (
    identidade_id UUID PRIMARY KEY REFERENCES public.identidade (id) ON DELETE CASCADE,
    modo          VARCHAR(10) NOT NULL DEFAULT 'auto' CHECK (modo IN ('auto', 'usar', 'criar')),
    contato_uuid  TEXT,
    contato_nome  TEXT,
    completado_em TIMESTAMPTZ,
    atualizado_em TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 4) Forma padrão do nome (linha única)
CREATE TABLE IF NOT EXISTS public.identidade_config (
    id          BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (id),
    nome_padrao VARCHAR(20) NOT NULL DEFAULT 'sophia' CHECK (nome_padrao IN ('sophia', 'eskolare'))
);
INSERT INTO public.identidade_config (id) VALUES (TRUE) ON CONFLICT DO NOTHING;

-- 5) Em qual conta do CA o envio foi feito (trava contra misturar teste e produção)
ALTER TABLE public.eskolare_orders   ADD COLUMN IF NOT EXISTS conta_azul_ambiente VARCHAR(20);
ALTER TABLE public.eskolare_payments ADD COLUMN IF NOT EXISTS conta_azul_ambiente VARCHAR(20);

-- 6) RLS: bloqueia a chave anon (o backend conecta como postgres)
ALTER TABLE public.identidade                ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.identidade_membro         ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.identidade_contato_ca     ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.identidade_contato_ca_dev ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.identidade_config         ENABLE ROW LEVEL SECURITY;

COMMIT;

-- Conferência (esperado: tabelas = 5, com_rls = 5, colunas = 2, nome_padrao = sophia)
SELECT (SELECT COUNT(*) FROM pg_tables WHERE schemaname = 'public' AND tablename LIKE 'identidade%') AS tabelas,
       (SELECT COUNT(*) FROM pg_tables WHERE schemaname = 'public' AND tablename LIKE 'identidade%' AND rowsecurity) AS com_rls,
       (SELECT COUNT(*) FROM information_schema.columns
         WHERE table_schema = 'public' AND column_name = 'conta_azul_ambiente') AS colunas,
       (SELECT nome_padrao FROM public.identidade_config) AS nome_padrao;
