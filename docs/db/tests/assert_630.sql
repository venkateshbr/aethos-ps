BEGIN;
SET LOCAL search_path = public, extensions, pg_catalog;
DO $$
DECLARE
    t1 uuid;
    t2 uuid;
    client uuid;
    engagement uuid;
    own_run uuid;
    other_run uuid;
    invoice uuid;
BEGIN
    INSERT INTO tenants(name, slug, country) VALUES ('Synthetic 1','synthetic-630-1','SG') RETURNING id INTO t1;
    INSERT INTO tenants(name, slug, country) VALUES ('Synthetic 2','synthetic-630-2','SG') RETURNING id INTO t2;
    INSERT INTO clients(tenant_id, name) VALUES (t1, 'Synthetic') RETURNING id INTO client;
    INSERT INTO engagements(tenant_id, client_id, name, billing_arrangement)
      VALUES (t1, client, 'Synthetic', 'time_and_materials') RETURNING id INTO engagement;
    INSERT INTO billing_runs(tenant_id, name, period_start, period_end)
      VALUES (t1, 'Own run', '2026-01-01', '2026-01-31') RETURNING id INTO own_run;
    INSERT INTO billing_runs(tenant_id, name, period_start, period_end)
      VALUES (t2, 'Other run', '2026-01-01', '2026-01-31') RETURNING id INTO other_run;
    UPDATE billing_runs SET approved_at=now(), invoiced_at=now() WHERE id=own_run;
    INSERT INTO invoices(tenant_id, engagement_id, client_id, billing_run_id)
      VALUES (t1, engagement, client, own_run) RETURNING id INTO invoice;
    UPDATE invoices SET billing_run_id=NULL WHERE id=invoice;
    BEGIN
        UPDATE invoices SET billing_run_id=other_run WHERE id=invoice;
        RAISE EXCEPTION 'cross-tenant billing run was accepted';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
    BEGIN
        UPDATE invoices SET total=-1 WHERE id=invoice;
        RAISE EXCEPTION 'negative total was accepted';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        UPDATE billing_runs SET period_end='2025-12-31' WHERE id=own_run;
        RAISE EXCEPTION 'reversed period was accepted';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
END $$;
ROLLBACK;
