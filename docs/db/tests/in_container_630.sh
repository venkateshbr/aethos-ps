#!/usr/bin/env bash
# Invoked only inside the disposable container by run_630.sh.
set -euo pipefail
# Ephemeral, container-local bootstrap authentication; never logged or mounted.
POSTGRES_PASSWORD=$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')
export POSTGRES_PASSWORD PGPASSWORD=$POSTGRES_PASSWORD
docker-entrypoint.sh postgres -D /etc/postgresql -c listen_addresses=localhost >/evidence/postgres.log 2>&1 &
server=$!
trap 'kill -TERM "$server" 2>/dev/null || true; wait "$server" || true' EXIT
for _ in {1..60}; do
    if pg_isready -h 127.0.0.1 -q; then break; fi
    kill -0 "$server" || { printf 'Postgres bootstrap failed\n' >&2; exit 1; }
    sleep 1
done
export PGUSER=supabase_admin PGOPTIONS='-c client_min_messages=warning'
pg_isready -h 127.0.0.1 -q
sql() { psql -XqAt -v ON_ERROR_STOP=1 "$@"; }
snapshot() { sql -d "$1" -v legacy="$2" -f /repo/docs/db/sql/snapshot_630.sql; }
server_version=$(sql -d postgres -c 'show server_version')
echo "PostgreSQL $server_version"
sql -d postgres <<'SQL'
CREATE SCHEMA IF NOT EXISTS storage;
CREATE TABLE IF NOT EXISTS storage.buckets (id text PRIMARY KEY, name text, public boolean, file_size_limit bigint, allowed_mime_types text[]);
CREATE TABLE IF NOT EXISTS storage.objects (bucket_id text, name text);
ALTER TABLE storage.objects ENABLE ROW LEVEL SECURITY;
CREATE OR REPLACE FUNCTION storage.foldername(name text) RETURNS text[] LANGUAGE sql IMMUTABLE AS $$ SELECT string_to_array(name,'/') $$;
SQL
createdb -T template0 clean
# Copy the image bootstrap without its extension ACLs. Background workers stay
# attached to postgres; they do not prevent templating the clean database.
pg_dump -Fc -d postgres | pg_restore --no-acl --exit-on-error -d clean
cd /repo/backend/supabase/migrations
history=0
for file in [0-9]*.sql; do
    if [[ ${file:0:4} > 0123 ]]; then break; fi
    sql -d clean -f "$file" >/dev/null
    history=$((history+1))
done
[[ $history = 118 ]]
snapshot clean off >/evidence/clean-0123.jsonl
createdb -T clean legacy
sql -d legacy -f /repo/docs/db/tests/legacy_shape.sql
sql -d legacy -f /repo/docs/db/tests/legacy_data_630.sql
for file in [0-9]*.sql; do
    if [[ ${file:0:4} > 0103 ]]; then break; fi
    printf "INSERT INTO supabase_migrations.schema_migrations VALUES ('%s');\n" "${file:0:4}"
done | sql -d legacy
snapshot legacy on >/evidence/legacy.jsonl
# Regression fixtures: missing post-0103 DDL; incorrect ledger; unapplied 0104 DML.
# Keep independent negative snapshots, with otherwise healthy shape.
createdb -T legacy bad_history
sql -d bad_history -c "INSERT INTO supabase_migrations.schema_migrations VALUES ('0104')"
snapshot bad_history on >/evidence/bad-history.jsonl
createdb -T legacy bad_ddl
sql -d bad_ddl -c 'DROP INDEX public.ux_bill_payment_items_active_bill'
snapshot bad_ddl on >/evidence/bad-ddl.jsonl
createdb -T legacy bad_data
sql -d bad_data -c "UPDATE public.security_privileges SET label='Atlas Chat' WHERE code='atlas.chat'"
snapshot bad_data on >/evidence/bad-data.jsonl

createdb -T legacy bad_row
sql -d bad_row -c "UPDATE public.billing_runs SET period_end=period_start-1 WHERE name='Existing synthetic run'"
snapshot bad_row on >/evidence/bad-row-before.jsonl
if sql -d bad_row -f 0124_reconcile_billing_schema.sql >/evidence/bad-row.log 2>&1; then
    echo '0124 unexpectedly accepted a reversed period' >&2; exit 1
fi
grep -q 'check constraint "billing_runs_period_order".*violated' /evidence/bad-row.log
snapshot bad_row on >/evidence/bad-row-after.jsonl
cmp /evidence/bad-row-before.jsonl /evidence/bad-row-after.jsonl
echo 'invalid legacy period: 0124 refused and rolled back all catalog changes'

# Preserve the legacy history: 0124 is executed, not falsely baselined.
for db in clean legacy; do
    sql -d "$db" -f 0124_reconcile_billing_schema.sql
    sql -d "$db" -f /repo/docs/db/tests/assert_630.sql
    sql -d "$db" -f 0124_reconcile_billing_schema.sql
    echo "$db: reconciliation, integrity assertions and rerun passed"
done
sql -d legacy <<'SQL'
DO $$ BEGIN
    IF (SELECT count(*) FROM public.invoices i JOIN public.billing_runs r
        ON (i.tenant_id, i.billing_run_id) = (r.tenant_id, r.id)
        WHERE i.notes='Existing synthetic document' AND i.type='credit_note'
          AND i.subtotal=50 AND i.total=50 AND r.approved_at IS NULL) <> 1 THEN
        RAISE EXCEPTION 'legacy invoice values or billing run link were not preserved';
    END IF;
END $$;
SQL
echo 'existing legacy invoice and same-tenant billing-run link were preserved'
snapshot clean off >/evidence/clean-0124.jsonl
snapshot legacy on >/evidence/reconciled.jsonl
