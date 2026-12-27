-- 0124 — migration ledger (#625, FA7a)
--
-- Records which migration files have been applied, so the deploy-time applier
-- (backend/scripts/apply_migrations.py) can apply exactly the files a database
-- lacks. The applier also creates this table if it is missing (it needs the
-- ledger before it can run any migration); this file keeps a database built
-- from the migration files identical. Idempotent.
--
-- Not tenant data: no tenant_id. RLS is enabled with no policies and API roles
-- are revoked, so the table is unreachable through PostgREST.

CREATE TABLE IF NOT EXISTS public.schema_migration_ledger (
    filename    TEXT PRIMARY KEY,
    checksum    TEXT NOT NULL,
    applied_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    baselined   BOOLEAN NOT NULL DEFAULT false
);

ALTER TABLE public.schema_migration_ledger ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON public.schema_migration_ledger FROM PUBLIC, anon, authenticated;
