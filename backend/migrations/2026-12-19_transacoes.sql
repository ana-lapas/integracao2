-- Transações financeiras da Eskolare + baixa automática no Conta Azul quando a parcela é sacada.
-- Rodar no SQL Editor do Supabase ANTES de publicar o backend novo.
-- Idempotente. Não altera eskolare_orders nem eskolare_payments.
BEGIN;

-- 0) Versões antigas destas tabelas (de uma tentativa anterior, com raw_payload/attempts/run_after)
--    são trocadas pelas novas, mas SÓ se estiverem vazias. Com dados, para tudo e não apaga nada.
--    Sem CASCADE: se algo inesperado depender delas, o DROP falha em vez de apagar junto.
DO $$
DECLARE
    t RECORD;
    n BIGINT;
BEGIN
    FOR t IN SELECT * FROM (VALUES
        ('eskolare_transactions', 'payment_uid'),   -- coluna que só existe no formato novo
        ('outbox_jobs',           'tipo'),
        ('eskolare_batches',      'anticipation_amount')  -- por último: as outras apontam para ela
    ) AS v(tabela, marcador)
    LOOP
        CONTINUE WHEN to_regclass('public.' || t.tabela) IS NULL;
        CONTINUE WHEN EXISTS (SELECT 1 FROM information_schema.columns
                              WHERE table_schema = 'public' AND table_name = t.tabela AND column_name = t.marcador);
        EXECUTE format('SELECT COUNT(*) FROM public.%I', t.tabela) INTO n;
        IF n > 0 THEN
            RAISE EXCEPTION 'public.% está no formato antigo e tem % linhas: nada foi alterado. Revise antes de migrar.', t.tabela, n;
        END IF;
        EXECUTE format('DROP TABLE public.%I', t.tabela);
        RAISE NOTICE 'public.% (formato antigo, vazia) removida', t.tabela;
    END LOOP;
END $$;

-- 1) Espelho das transações (fonte de verdade do dinheiro). NUNCA guardar cartão,
--    conta bancária do saque nem o link do comprovante: o sync descarta antes de gravar.
CREATE TABLE IF NOT EXISTS public.eskolare_transactions (
    eskolare_uid        UUID PRIMARY KEY,
    batch_uid           UUID,                 -- nulo nos saques (event = 'withdrawal')
    batch_number        VARCHAR(50),
    installment         INTEGER,
    payment_uid         UUID,
    payment_code        VARCHAR(100),
    order_number        VARCHAR(100),
    event               VARCHAR(50) NOT NULL, -- sale, commission-payable, anticipation-cost, chargeback, withdrawal...
    type                VARCHAR(10),          -- credit | debit
    status              VARCHAR(30) NOT NULL, -- pending, available, withdrawn, completed, reverted
    amount              NUMERIC(12,2) NOT NULL,
    date                TIMESTAMPTZ,          -- liquidação
    withdrawal_uid      UUID,
    withdrawal_code     VARCHAR(50),
    withdrawal_date     TIMESTAMPTZ,          -- withdrawal.date_completed: data do dinheiro na conta da escola
    date_created        TIMESTAMPTZ,
    date_updated        TIMESTAMPTZ NOT NULL,
    sincronizado_em     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_esk_tx_batch ON public.eskolare_transactions (batch_uid, installment);
CREATE INDEX IF NOT EXISTS idx_esk_tx_payment ON public.eskolare_transactions (payment_uid);
CREATE INDEX IF NOT EXISTS idx_esk_tx_updated ON public.eskolare_transactions (date_updated);

-- 2) Uma linha por batch + parcela (o batch da Eskolare é o pagamento inteiro).
--    Valores e status são recalculados das transações; os campos conta_azul_* só o worker grava.
CREATE TABLE IF NOT EXISTS public.eskolare_batches (
    id                      BIGSERIAL PRIMARY KEY,
    eskolare_uid            UUID NOT NULL,      -- batch.uid
    installment             INTEGER NOT NULL,   -- parcela (1-based)
    batch_number            VARCHAR(50),
    payment_uid             UUID,
    payment_code            VARCHAR(100),
    order_number            VARCHAR(100),
    batch_status            VARCHAR(20) NOT NULL, -- REVERTED > WITHDRAWN > COMPLETED > AVAILABLE > PENDING
    tem_chargeback          BOOLEAN NOT NULL DEFAULT FALSE,
    gross_amount            NUMERIC(12,2),
    commission_amount       NUMERIC(12,2),
    anticipation_amount     NUMERIC(12,2),
    net_amount              NUMERIC(12,2),
    data_liquidacao         TIMESTAMPTZ,
    withdrawal_code         VARCHAR(50),
    data_saque              TIMESTAMPTZ,
    conta_azul_parcela_id   VARCHAR(255),
    conta_azul_baixa_id     VARCHAR(255),
    conta_azul_ambiente     VARCHAR(20),
    status_envio            VARCHAR(30) NOT NULL DEFAULT 'PENDENTE_ENVIO',
    mensagem_erro           TEXT,
    atualizado_em           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (eskolare_uid, installment)
);
CREATE INDEX IF NOT EXISTS idx_esk_batches_payment ON public.eskolare_batches (payment_uid);
CREATE INDEX IF NOT EXISTS idx_esk_batches_envio ON public.eskolare_batches (status_envio);

-- 3) Fila de trabalhos para o Conta Azul (dedup_key garante 1 job por baixa)
CREATE TABLE IF NOT EXISTS public.outbox_jobs (
    id            BIGSERIAL PRIMARY KEY,
    tipo          VARCHAR(40) NOT NULL,
    dedup_key     VARCHAR(200) NOT NULL UNIQUE,
    batch_id      BIGINT REFERENCES public.eskolare_batches (id) ON DELETE CASCADE,
    ambiente      VARCHAR(20) NOT NULL,
    status        VARCHAR(10) NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'RUNNING', 'DONE', 'FAILED')),
    tentativas    INTEGER NOT NULL DEFAULT 0,
    proxima_em    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    iniciado_em   TIMESTAMPTZ,
    ultimo_erro   TEXT,
    criado_em     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    atualizado_em TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_outbox_fila ON public.outbox_jobs (status, proxima_em);

-- 4) RLS: bloqueia a chave anon (o backend conecta como postgres)
ALTER TABLE public.eskolare_transactions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.eskolare_batches      ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.outbox_jobs           ENABLE ROW LEVEL SECURITY;

COMMIT;

-- Conferência (esperado: 3 tabelas, todas com rls = true)
SELECT tablename, rowsecurity AS rls FROM pg_tables
WHERE schemaname = 'public' AND tablename IN ('eskolare_transactions', 'eskolare_batches', 'outbox_jobs');
