BEGIN;
-- Synthetic W0 shape; not a dump or an assertion of the retired policy body.
ALTER TABLE public.billing_runs DROP COLUMN approved_at, DROP COLUMN approved_by,
  DROP COLUMN invoiced_at, DROP CONSTRAINT billing_runs_period_order;
ALTER TABLE public.invoices DROP CONSTRAINT ck_invoices_subtotal_pos,
  DROP CONSTRAINT ck_invoices_tax_total_pos, DROP CONSTRAINT ck_invoices_total_pos,
  ADD COLUMN billing_run_id uuid REFERENCES public.billing_runs(id),
  ADD COLUMN type text NOT NULL DEFAULT 'invoice' CHECK (type IN ('invoice','credit_note'));
ALTER TABLE public.invoice_lines DROP CONSTRAINT ck_il_tax_amount_pos;
CREATE INDEX idx_billing_runs_tenant_id ON public.billing_runs (tenant_id);
CREATE POLICY billing_runs_tenant ON public.billing_runs TO authenticated USING (false);
CREATE SCHEMA IF NOT EXISTS supabase_migrations;
CREATE TABLE supabase_migrations.schema_migrations(version text PRIMARY KEY);
CREATE FUNCTION public.rls_auto_enable() RETURNS event_trigger LANGUAGE plpgsql AS $$ BEGIN NULL; END $$;
CREATE EVENT TRIGGER ensure_rls ON ddl_command_end EXECUTE FUNCTION public.rls_auto_enable();
COMMIT;
