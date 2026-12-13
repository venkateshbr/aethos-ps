-- =============================================================================
-- Migration 0123: Employee ERP firewall on agent_tool_invocations (#606, B1)
--
-- 0116 put the RESTRICTIVE `erp_member_only` policy on agent_runs but not on
-- agent_tool_invocations, so any tenant member -- including a timesheet
-- `employee` login -- could read tool-call rows over direct PostgREST. The
-- broker now writes a metadata-only summary there (hashes + allowlisted counts),
-- so close the gap with the same additive, reversible technique as 0115/0116.
--
-- Defence in depth only: existing policies (tenant_isolation,
-- authenticated_member_read) are untouched and the restrictive policy is AND-ed
-- with them; service_role bypasses RLS so backend writers are unaffected.
-- Idempotent. Rollback:
--   DROP POLICY IF EXISTS erp_member_only ON public.agent_tool_invocations;
-- Prahari-gated (RLS migration).
-- =============================================================================

BEGIN;

DO $$
BEGIN
    IF to_regclass('public.agent_tool_invocations') IS NULL THEN
        RAISE NOTICE 'skip agent_tool_invocations, table not present';
        RETURN;
    END IF;
    DROP POLICY IF EXISTS "erp_member_only" ON public.agent_tool_invocations;
    CREATE POLICY "erp_member_only" ON public.agent_tool_invocations
        AS RESTRICTIVE
        FOR ALL
        TO authenticated
        USING (public.is_tenant_erp_member(auth.uid(), tenant_id))
        WITH CHECK (public.is_tenant_erp_member(auth.uid(), tenant_id));
END $$;

COMMIT;
