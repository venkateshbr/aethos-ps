-- Read-only; use psql -XqAt -v ON_ERROR_STOP=1, PG17 on both sides.
-- One JSON record per structural catalog entry. Ignore physical column order,
-- ACLs, ownership, comments, and non-public schemas (separately reviewed).
-- W0's provider-managed event-trigger routine is the sole public exclusion.
WITH rel AS (
    SELECT * FROM pg_class WHERE relnamespace = 'public'::regnamespace
      AND relkind IN ('r','p','v','m','f','S')
), entries(kind, key, definition) AS (
    SELECT 'relation', relname::text, jsonb_build_array(relkind, relpersistence,
        relrowsecurity, relforcerowsecurity, relreplident, reloptions,
        CASE WHEN relkind IN ('v','m') THEN pg_get_viewdef(oid) END,
        CASE WHEN relkind = 'p' THEN pg_get_partkeydef(oid) END,
        pg_get_expr(relpartbound, oid)) FROM rel
    UNION ALL
    SELECT 'column', r.relname || '.' || a.attname, jsonb_build_array(
        format_type(a.atttypid,a.atttypmod), a.attnotnull, a.attidentity, a.attgenerated,
        a.attcollation::regcollation::text, pg_get_expr(d.adbin,d.adrelid))
    FROM rel r JOIN pg_attribute a ON a.attrelid=r.oid
    LEFT JOIN pg_attrdef d ON (d.adrelid,d.adnum)=(r.oid,a.attnum)
    WHERE a.attnum > 0 AND NOT a.attisdropped
    UNION ALL
    SELECT 'constraint', r.relname || '.' || c.conname, jsonb_build_array(pg_get_constraintdef(c.oid),c.convalidated)
    FROM pg_constraint c JOIN rel r ON r.oid=c.conrelid
    UNION ALL
    SELECT 'index', r.relname || '.' || ci.relname, jsonb_build_array(pg_get_indexdef(i.indexrelid),i.indisvalid,i.indisready,i.indislive)
    FROM pg_index i JOIN rel r ON r.oid=i.indrelid JOIN pg_class ci ON ci.oid=i.indexrelid
    UNION ALL
    SELECT 'trigger', r.relname || '.' || t.tgname, jsonb_build_array(pg_get_triggerdef(t.oid),t.tgenabled)
    FROM pg_trigger t JOIN rel r ON r.oid=t.tgrelid WHERE NOT t.tgisinternal
    UNION ALL
    SELECT 'policy', r.relname || '.' || p.polname, jsonb_build_array(p.polcmd,p.polpermissive,
        ARRAY(SELECT (CASE WHEN role_oid=0 THEN 'public' ELSE pg_get_userbyid(role_oid)::text END) COLLATE "C"
              FROM unnest(p.polroles) AS roles(role_oid) ORDER BY 1),
        pg_get_expr(p.polqual,p.polrelid),pg_get_expr(p.polwithcheck,p.polrelid))
    FROM pg_policy p JOIN rel r ON r.oid=p.polrelid
    UNION ALL
    SELECT 'routine', p.proname || '(' || pg_get_function_identity_arguments(p.oid) || ')', to_jsonb(pg_get_functiondef(p.oid))
    FROM pg_proc p WHERE p.pronamespace='public'::regnamespace AND p.prokind IN ('f','p','w')
      AND NOT (p.proname='rls_auto_enable' AND p.pronargs=0 AND p.prorettype='event_trigger'::regtype)
    UNION ALL
    SELECT 'enum', t.typname::text, to_jsonb(array_agg(e.enumlabel ORDER BY e.enumsortorder))
    FROM pg_type t JOIN pg_enum e ON e.enumtypid=t.oid WHERE t.typnamespace='public'::regnamespace GROUP BY t.oid
    UNION ALL
    SELECT 'sequence', r.relname::text, jsonb_build_array(s.seqtypid::regtype::text,s.seqstart,s.seqincrement,s.seqmax,s.seqmin,s.seqcache,s.seqcycle)
    FROM pg_sequence s JOIN rel r ON r.oid=s.seqrelid
)
SELECT jsonb_build_array(kind,key,definition) FROM entries ORDER BY kind COLLATE "C",key COLLATE "C";
