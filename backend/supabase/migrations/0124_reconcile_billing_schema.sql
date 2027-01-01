-- #630: forward-only convergence of the clean 0123 replay and the W0 legacy shape.
-- Do not run this to guess whether 0104–0123 have taken effect. See docs/db/BASELINE_630.md.
-- No business-row rewrites. An invalid legacy row aborts the entire migration.
BEGIN;
SET LOCAL search_path = public, pg_catalog;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '2min';

ALTER TABLE public.billing_runs
    ADD COLUMN IF NOT EXISTS approved_at timestamptz,
    ADD COLUMN IF NOT EXISTS approved_by uuid,
    ADD COLUMN IF NOT EXISTS invoiced_at timestamptz;
ALTER TABLE public.invoices
    ADD COLUMN IF NOT EXISTS billing_run_id uuid,
    ADD COLUMN IF NOT EXISTS type text NOT NULL DEFAULT 'invoice';

DO $$
DECLARE
    spec record;
    existing text;
BEGIN
    FOR spec IN SELECT * FROM (VALUES
        ('billing_runs'::regclass, 'approved_at', 'timestamp with time zone', false, NULL),
        ('billing_runs'::regclass, 'approved_by', 'uuid', false, NULL),
        ('billing_runs'::regclass, 'invoiced_at', 'timestamp with time zone', false, NULL),
        ('invoices'::regclass, 'billing_run_id', 'uuid', false, NULL),
        ('invoices'::regclass, 'type', 'text', true, '''invoice''::text')
    ) AS cols(rel, name, typ, required, default_expr)
    LOOP
        IF NOT EXISTS (
            SELECT 1 FROM pg_attribute a
            LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
            WHERE a.attrelid = spec.rel AND a.attname = spec.name AND NOT a.attisdropped
              AND format_type(a.atttypid, a.atttypmod) = spec.typ AND a.attnotnull = spec.required
              AND a.attgenerated = '' AND a.attidentity = ''
              AND pg_get_expr(d.adbin, d.adrelid) IS NOT DISTINCT FROM spec.default_expr
        ) THEN
            RAISE EXCEPTION '#630: unexpected column shape %.%', spec.rel, spec.name;
        END IF;
    END LOOP;

    -- Require the canonical access path before removing the legacy policy and index.
    IF NOT EXISTS (
        SELECT 1 FROM pg_policy p JOIN pg_class c ON c.oid = p.polrelid
        WHERE c.oid = 'billing_runs'::regclass AND c.relrowsecurity
          AND p.polname = 'authenticated_member_read' AND p.polpermissive AND p.polcmd = 'r'
          AND p.polroles = ARRAY['authenticated'::regrole::oid] AND p.polwithcheck IS NULL
          AND pg_get_expr(p.polqual, p.polrelid) = 'is_tenant_member(auth.uid(), tenant_id)'
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_index i
        WHERE i.indexrelid = to_regclass('public.ix_billing_runs_tenant_created')
          AND i.indrelid = 'billing_runs'::regclass AND i.indisvalid
          AND pg_get_indexdef(i.indexrelid) =
              'CREATE INDEX ix_billing_runs_tenant_created ON public.billing_runs USING btree (tenant_id, created_at DESC)'
    ) THEN
        RAISE EXCEPTION '#630: canonical billing-run policy/index not found; verify 0122 prerequisites';
    END IF;

    -- Stage CHECK/FK definitions before explicit validation. Preserve the original
    -- non-negative storage contract; #517 owns credit-note posting semantics.
    FOR spec IN SELECT * FROM (VALUES
        ('billing_runs'::regclass, 'billing_runs_period_order', 'CHECK ((period_end >= period_start))'),
        ('billing_runs'::regclass, 'billing_runs_tenant_id_id_key', 'UNIQUE (tenant_id, id)'),
        ('invoices'::regclass, 'invoices_type_check', 'CHECK ((type = ANY (ARRAY[''invoice''::text, ''credit_note''::text])))'),
        ('invoices'::regclass, 'ck_invoices_subtotal_pos', 'CHECK ((subtotal >= (0)::numeric))'),
        ('invoices'::regclass, 'ck_invoices_tax_total_pos', 'CHECK ((tax_total >= (0)::numeric))'),
        ('invoices'::regclass, 'ck_invoices_total_pos', 'CHECK ((total >= (0)::numeric))'),
        ('invoice_lines'::regclass, 'ck_il_tax_amount_pos', 'CHECK ((tax_amount >= (0)::numeric))'),
        ('invoices'::regclass, 'invoices_tenant_billing_run_fkey', 'FOREIGN KEY (tenant_id, billing_run_id) REFERENCES billing_runs(tenant_id, id)')
    ) AS constraints(rel, name, definition)
    LOOP
        SELECT pg_get_constraintdef(oid) INTO existing FROM pg_constraint
            WHERE conrelid = spec.rel AND conname = spec.name;
        IF existing IS NULL THEN
            EXECUTE format('ALTER TABLE %s ADD CONSTRAINT %I %s%s', spec.rel, spec.name,
                spec.definition, CASE WHEN spec.definition LIKE 'UNIQUE%' THEN '' ELSE ' NOT VALID' END);
        ELSIF regexp_replace(existing, ' NOT VALID$', '') <> spec.definition THEN
            RAISE EXCEPTION '#630: unexpected constraint %.%', spec.rel, spec.name;
        END IF;
        IF spec.definition NOT LIKE 'UNIQUE%' THEN
            EXECUTE format('ALTER TABLE %s VALIDATE CONSTRAINT %I', spec.rel, spec.name);
        END IF;
    END LOOP;

    SELECT pg_get_constraintdef(oid) INTO existing FROM pg_constraint
        WHERE conrelid = 'invoices'::regclass AND conname = 'invoices_billing_run_id_fkey';
    IF existing IS NOT NULL AND existing <> 'FOREIGN KEY (billing_run_id) REFERENCES billing_runs(id)' THEN
        RAISE EXCEPTION '#630: unexpected legacy invoice run FK';
    END IF;
END $$;

ALTER TABLE public.invoices DROP CONSTRAINT IF EXISTS invoices_billing_run_id_fkey;
DROP POLICY IF EXISTS billing_runs_tenant ON public.billing_runs;
DROP INDEX IF EXISTS public.idx_billing_runs_tenant_id;

COMMIT;
