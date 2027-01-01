-- Only for the disposable legacy clone: an existing linked invoice must survive.
SET search_path = public, extensions, pg_catalog;
DO $$
DECLARE
    t uuid;
    c uuid;
    e uuid;
    r uuid;
BEGIN
    INSERT INTO tenants(name, slug, country) VALUES ('Existing synthetic tenant','existing-630','SG') RETURNING id INTO t;
    PERFORM seed_standard_coa(t);
    INSERT INTO clients(tenant_id, name) VALUES (t, 'Existing synthetic client') RETURNING id INTO c;
    INSERT INTO engagements(tenant_id, client_id, name, billing_arrangement)
        VALUES (t, c, 'Existing synthetic engagement', 'time_and_materials') RETURNING id INTO e;
    INSERT INTO billing_runs(tenant_id, name, period_start, period_end)
        VALUES (t, 'Existing synthetic run', '2026-01-01', '2026-01-31') RETURNING id INTO r;
    INSERT INTO invoices(tenant_id, engagement_id, client_id, billing_run_id, type, notes, subtotal, total)
        VALUES (t, e, c, r, 'credit_note', 'Existing synthetic document', 50, 50);
END $$;
