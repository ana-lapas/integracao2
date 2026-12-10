-- Conta Azul: ambiente de teste isolado + mapeamento de produtos da Eskolare.
-- Rodar no SQL Editor do Supabase ANTES de conectar a conta de teste.
-- Idempotente. Não apaga nem altera nenhuma linha existente.
BEGIN;

-- 1) O token de produção foi gravado com id = 1 fixo, sem usar a sequência.
--    Sem este ajuste, o 1º token do ambiente de teste colidiria com ele na PK.
--    Depois dele, a credencial 'development' recebe o id 2.
SELECT setval(
    'public.conta_azul_credentials_id_seq',
    GREATEST((SELECT COALESCE(MAX(id), 1) FROM public.conta_azul_credentials),
             (SELECT last_value FROM public.conta_azul_credentials_id_seq)),
    true
);

-- 2) Produtos da Eskolare → categoria do Conta Azul.
--    Os UUIDs de categoria mudam de uma conta para outra: 1 tabela por ambiente.
CREATE TABLE IF NOT EXISTS public.eskolare_products (
    eskolare_uid         UUID PRIMARY KEY,
    title                TEXT NOT NULL,
    product_class        TEXT,
    origem               VARCHAR(20) NOT NULL DEFAULT 'catalogo'
                         CHECK (origem IN ('catalogo', 'pedido')),
    conta_azul_uuid      VARCHAR(255),          -- NULL = pendente de mapeamento
    categoria_conta_azul TEXT,
    sincronizado_em      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS public.eskolare_products_dev (
    eskolare_uid         UUID PRIMARY KEY,
    title                TEXT NOT NULL,
    product_class        TEXT,
    origem               VARCHAR(20) NOT NULL DEFAULT 'catalogo'
                         CHECK (origem IN ('catalogo', 'pedido')),
    conta_azul_uuid      VARCHAR(255),
    categoria_conta_azul TEXT,
    sincronizado_em      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_esk_products_title     ON public.eskolare_products (title);
CREATE INDEX IF NOT EXISTS idx_esk_products_dev_title ON public.eskolare_products_dev (title);

-- 3) Cópias vazias das tabelas de apoio para o ambiente de teste.
--    As originais continuam só de produção (o Streamlit também as usa).
CREATE TABLE IF NOT EXISTS public.conta_azul_config_dev (
    id               SERIAL PRIMARY KEY,
    conta_financeira VARCHAR(255) NOT NULL,
    categoria        VARCHAR(255) NOT NULL,
    created_at       TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS public.mapeamento_categorias_dev (
    id                   SERIAL PRIMARY KEY,
    nome_sophia          VARCHAR(255) NOT NULL UNIQUE,
    uuid_conta_azul      VARCHAR(255) NOT NULL,
    categoria_conta_azul VARCHAR(255),
    criado_em            TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS public.conta_azul_contato_dev (
    id           SERIAL PRIMARY KEY,
    nome         VARCHAR(255) NOT NULL UNIQUE,
    contato_uuid VARCHAR(255) NOT NULL,
    criado_em    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 4) RLS como nas demais tabelas: bloqueia a chave anon do frontend.
--    O backend conecta como `postgres`, que ignora RLS.
ALTER TABLE public.eskolare_products         ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.eskolare_products_dev     ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.conta_azul_config_dev     ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.mapeamento_categorias_dev ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.conta_azul_contato_dev    ENABLE ROW LEVEL SECURITY;

COMMIT;

-- Conferência (esperado: 5 tabelas com rowsecurity = true)
SELECT tablename, rowsecurity FROM pg_tables
WHERE schemaname = 'public' AND (tablename LIKE '%\_dev' OR tablename = 'eskolare_products');
