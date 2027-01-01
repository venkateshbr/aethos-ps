-- Command: psql -XqAt -v ON_ERROR_STOP=1 -v legacy=on|off -f this_file
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL search_path = pg_catalog;
SET LOCAL statement_timeout = '90s';
SET LOCAL lock_timeout = '5s';
SET LOCAL row_security = off;
\ir catalog_630.sql
\if :legacy
SELECT jsonb_build_array('environment', 'postgres_major', current_setting('server_version_num')::integer / 10000);
SELECT jsonb_build_array('environment', 'migration_ledger_absent', to_regclass('public.schema_migration_ledger') IS NULL);
SELECT jsonb_build_array('environment', 'ensure_rls',
    COALESCE(jsonb_agg(jsonb_build_array(evtname, evtevent, evtenabled, evttags,
        evtfoid IS NOT DISTINCT FROM to_regprocedure('public.rls_auto_enable()')) ORDER BY evtname), '[]'::jsonb))
FROM pg_event_trigger WHERE evtname = 'ensure_rls' OR evtfoid = to_regprocedure('public.rls_auto_enable()');
SELECT jsonb_build_array('history', version::text, true)
FROM supabase_migrations.schema_migrations ORDER BY version;

-- Only aggregate predicates. Unprovable old application outcomes are not inferred.
SELECT jsonb_build_array('violations', '0104_stale_labels', count(*))
FROM public.security_privileges WHERE code IN (
    'atlas.chat','atlas.tools.read','atlas.tools.execute_draft',
    'atlas.tools.execute_money_in','atlas.tools.execute_money_out'
) AND (label LIKE '%Atlas%' OR description LIKE '%Atlas%');
SELECT jsonb_build_array('violations', '0110_missing_or_conflicting_7910', count(*))
FROM public.tenants t WHERE NOT EXISTS (
    SELECT 1 FROM public.accounts a WHERE a.tenant_id=t.id AND a.code='7910'
      AND a.deleted_at IS NULL AND a.name='Unrealized FX Gain/Loss'
      AND a.account_type::text='expense' AND a.normal_balance='debit' AND a.is_system
);
SELECT jsonb_build_array('violations','0121_inconsistent_webhook_state',count(*))
FROM public.webhook_events WHERE attempts < 1 OR (processing_status='processed' AND error_class IS NOT NULL);
SELECT jsonb_build_array('violations','630_reversed_periods',count(*))
FROM public.billing_runs WHERE period_end < period_start;
SELECT jsonb_build_array('violations','630_negative_invoice_amounts',count(*))
FROM public.invoices WHERE subtotal < 0 OR tax_total < 0 OR total < 0;
SELECT jsonb_build_array('violations','630_negative_line_tax',count(*))
FROM public.invoice_lines WHERE tax_amount < 0;
SELECT jsonb_build_array('violations','630_orphaned_or_cross_tenant_runs',count(*))
FROM public.invoices i WHERE i.billing_run_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM public.billing_runs b WHERE (b.tenant_id,b.id)=(i.tenant_id,i.billing_run_id)
);
\endif
ROLLBACK;
