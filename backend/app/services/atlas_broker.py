"""Authorization and metadata-only auditing for the internal ERP broker."""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal

from fastapi import HTTPException, status

from app.agents.tool_registry import ToolRiskClass, action_type_for_tool
from app.core.rbac import MEMBER_FLOOR_ROLE, UserRole, role_meets_minimum
from app.services.agent_run_ledger import AgentRunLedger, ToolInvocationStatus
from app.services.agent_tool_policy import AgentToolPolicy
from app.services.atlas_context import AtlasToolContext
from app.services.atlas_write_authz import AtlasWriteDenied, require_atlas_write_role
from app.services.security_service import SecurityService
from supabase import Client

logger = logging.getLogger(__name__)
_DENIED = "You do not have permission to perform this ERP operation, or it has been disabled."

# Metadata-only snapshots (#594 posture): hashes cover the full payloads, but the
# persisted snapshot is limited to these scalar keys plus a few derived counts.
_INPUT_SUMMARY_KEYS = ("period", "period_start", "period_end", "limit", "minimum_days_overdue")
_OUTPUT_SUMMARY_KEYS = (
    "status",
    "truncated",
    "requires_review",
    "created_review_tasks",
    "review_tasks_created",
    "suggestion_id",
    "action_type",
    "generated_statement_package",
    "finance_ops_check",
)
_MAX_SUMMARY_STR = 64
_MAX_SECTIONS = 20
# Failure reasons that are genuine tool errors and may feed the circuit breaker.
# Policy denials, role denials and unavailable operations are "skipped" and never do.
_BREAKER_REASONS = frozenset({"operation_failed", "handler_exception"})


@dataclass(frozen=True)
class BrokerTool:
    handler: Callable[[Client, AtlasToolContext, dict[str, Any]], Awaitable[Any]]
    risk_class: ToolRiskClass
    privileges: tuple[str, ...]
    policy_tool: str | None = None
    agent_name: str = "copilot_agent"
    minimum_role: UserRole | None = None


def _denied() -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=_DENIED)


def _scalar(value: Any) -> bool:
    if isinstance(value, str):
        return len(value) <= _MAX_SUMMARY_STR
    return isinstance(value, bool | int | float)


def summarize_input(arguments: Any) -> dict[str, Any]:
    if not isinstance(arguments, dict):
        return {}
    return {k: arguments[k] for k in _INPUT_SUMMARY_KEYS if k in arguments and _scalar(arguments[k])}


def summarize_output(result: Any) -> dict[str, Any]:
    """Small allowlisted summary of a tool result; never the ERP rows themselves."""
    if not isinstance(result, dict):
        return {}
    summary: dict[str, Any] = {
        k: result[k] for k in _OUTPUT_SUMMARY_KEYS if k in result and _scalar(result[k])
    }
    findings = result.get("read_only_findings")
    if isinstance(findings, dict):
        summary["finding_sections"] = sorted(str(k) for k in findings)[:_MAX_SECTIONS]
    actions = result.get("recommended_actions")
    if isinstance(actions, list):
        summary["recommended_action_count"] = len(actions)
    return summary


async def dispatch_broker_tool(
    db: Client,
    context: AtlasToolContext,
    tool_name: str,
    tool: BrokerTool | None,
    arguments: dict[str, Any],
    *,
    source: Literal["tool_broker", "semantic_intent"] = "tool_broker",
) -> Any:
    ledger = AgentRunLedger(db, context.tenant_id)
    started_at = time.perf_counter()
    run_id = await ledger.start_run(
        agent_name="nous_hermes_broker" if source == "tool_broker" else "copilot_agent",
        trigger_type=source,
        user_id=context.user_id,
    )
    outcome: ToolInvocationStatus = "failed"
    reason: str | None = None
    result: Any = None
    try:
        if tool is None:
            outcome, reason = "skipped", "unavailable_operation"
            raise HTTPException(status_code=404, detail="Nous tool is not available")

        if tool.risk_class != "read_only":
            # One authorization model (#606, #529): every non-read-only BrokerTool
            # needs at least `member`, read from the authoritative membership row.
            # Fails closed (missing/unknown role, lookup error) before policy/handler.
            try:
                await require_atlas_write_role(
                    db, context.tenant_id, context.user_id, minimum=MEMBER_FLOOR_ROLE
                )
            except AtlasWriteDenied as exc:
                outcome, reason = "skipped", "write_role_denied"
                raise _denied() from exc

        policy_tool = tool.policy_tool or tool_name
        try:
            decision = await AgentToolPolicy(db, context.tenant_id).decide(
                agent_name=tool.agent_name,
                action_type=action_type_for_tool(tool.agent_name, policy_tool),
                tool_name=policy_tool,
                risk_class=tool.risk_class,
                user_id=context.user_id,
                required_privileges=tool.privileges,
            )
            role_allowed = True
            if decision.allowed and tool.minimum_role is not None:
                # Match require_role: the active membership row is authoritative,
                # not a legacy role projected from assigned catalog duties.
                membership = await SecurityService(db, context.tenant_id).tenant_user_membership(
                    context.user_id
                )
                role_allowed = membership is not None and role_meets_minimum(
                    UserRole(membership["role"]), tool.minimum_role
                )
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            outcome, reason = "skipped", "inactive_membership"
            raise _denied() from exc
        except Exception as exc:
            reason = "permission_check_unavailable"
            logger.warning("broker_permission_check_failed", extra={"operation": tool_name})
            raise HTTPException(
                status_code=503,
                detail="ERP permissions could not be verified. Please try again later.",
            ) from exc

        can_dispatch = (
            decision.execute_now if tool.risk_class == "read_only" else decision.route_to_hitl
        )
        if not (decision.allowed and can_dispatch):
            outcome, reason = "skipped", decision.reason
            raise _denied()
        if not role_allowed:
            outcome, reason = "skipped", "insufficient_membership_role"
            raise _denied()

        try:
            result = await tool.handler(db, context, arguments)
        except PermissionError as exc:
            outcome, reason = "skipped", "domain_permission_denied"
            raise _denied() from exc
        except HTTPException:
            # Caller-attributable (validation, 4xx): audited as failed, never a breaker input.
            reason = "handler_http_error"
            raise
        except Exception:
            reason = "handler_exception"
            raise
        if isinstance(result, dict) and result.get("policy_denied"):
            outcome, reason = "skipped", "downstream_policy_denied"
            raise _denied()
        if isinstance(result, dict) and result.get("error"):
            reason = "operation_failed"
        elif isinstance(result, dict) and result.get("requires_review"):
            outcome, reason = "skipped", "review_routed"
        else:
            outcome = "succeeded"
        return result
    finally:
        # One ledger writer: the policy tool name is the audited tool identity, so
        # the live specs and the legacy Copilot loop see the same names.
        feeds_breaker = tool is not None and outcome == "failed" and reason in _BREAKER_REASONS
        await ledger.record_tool_invocation(
            run_id,
            agent_name=tool.agent_name if feeds_breaker and tool is not None else None,
            action_type=(
                action_type_for_tool(tool.agent_name, tool.policy_tool or tool_name)
                if feeds_breaker and tool is not None
                else None
            ),
            tool_name=(tool.policy_tool or tool_name) if tool is not None else "unavailable_operation",
            risk_class=tool.risk_class if tool is not None else "read_only",
            input_payload=arguments if tool is not None else None,
            output_payload=result,
            status=outcome,
            duration_ms=int((time.perf_counter() - started_at) * 1000),
            error_message=reason,
            input_snapshot=summarize_input(arguments),
            output_snapshot=summarize_output(result),
        )
        await ledger.complete_run(
            run_id,
            status="succeeded" if outcome == "succeeded" or reason == "review_routed" else "failed",
        )
