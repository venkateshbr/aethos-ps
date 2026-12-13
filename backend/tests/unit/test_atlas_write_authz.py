"""Viewer/auditor must be refused before any draft or Inbox artifact (#606, #529).

Covers both write surfaces:

* the semantic router (``render_semantic_atlas_response``), and
* the Hermes tool broker (``POST /atlas-tools/execute``).

The fake DB only serves ``tenant_users``; touching any other table (which is how
drafts, Inbox tasks and agent_suggestions are created) fails the test.
"""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api.v1.endpoints import atlas_tools
from app.core.auth import CurrentUser
from app.core.db import get_service_role_client
from app.main import app
from app.services import atlas_context
from app.services.agent_tool_policy import AgentToolPolicy
from app.services.atlas_deterministic_responses import render_semantic_atlas_response

pytestmark = pytest.mark.unit

TENANT_ID = "11111111-1111-1111-1111-111111111111"
USER_ID = "22222222-2222-2222-2222-222222222222"
THREAD_ID = "thread-1"
BROKER_TOKEN = "broker-token"
SIGNING_SECRET = "context-secret"

READ_ONLY_ROLES = ["viewer", "auditor", "employee"]
LEDGER_TABLES = frozenset({"agent_runs", "agent_tool_invocations"})
WRITE_ROLES = ["member", "approver", "manager", "admin", "owner"]

ACTION_PLAN_PROMPT = (
    "Create the next recommended finance ops work items for 2026-06. "
    "Route the manager action plan to Inbox for review. "
    "Do not approve invoices, payments, journals, or emails directly."
)
INVOICE_PROMPT = (
    'Draft a customer invoice for engagement "Copilot Invoice Draft abc123 [E2E]" '
    "for period ending 2026-06-30. Use the draft_invoice tool. "
    "Create the Inbox review task without asking a follow-up question."
)


class _Result:
    def __init__(self, data: list[dict[str, Any]]) -> None:
        self.data = data


class _Query:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    def select(self, *_a: Any, **_k: Any) -> _Query:
        return self

    def insert(self, *_a: Any, **_k: Any) -> _Query:
        return self

    def update(self, *_a: Any, **_k: Any) -> _Query:
        return self

    def eq(self, *_a: Any, **_k: Any) -> _Query:
        return self

    def is_(self, *_a: Any, **_k: Any) -> _Query:
        return self

    def limit(self, *_a: Any, **_k: Any) -> _Query:
        return self

    def execute(self) -> _Result:
        return _Result(self._rows)


class _RoleDb:
    """Serves ``tenant_users`` only; any other table access is an artifact write."""

    def __init__(self, role: str | None) -> None:
        self.role = role
        self.tables: list[str] = []

    def table(self, name: str) -> _Query:
        self.tables.append(name)
        if name in LEDGER_TABLES:
            # #609 metadata-only audit ledger: allowed, even for refused calls.
            return _Query([{"id": "run-1"}])
        if name != "tenant_users":
            raise AssertionError(f"artifact/other table touched before authz: {name}")
        return _Query([{"role": self.role}] if self.role else [])


class _BrokenDb:
    def table(self, name: str) -> _Query:
        raise RuntimeError("db down")


def _user() -> CurrentUser:
    # The JWT role claim is deliberately privileged: authz must use tenant_users.
    return CurrentUser(user_id=USER_ID, email="x@example.com", role="owner")


# --------------------------------------------------------------------------- #
# Semantic router path
# --------------------------------------------------------------------------- #


@pytest.fixture
def artifact_spies(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []

    async def _plan(*_a: Any, **_k: Any) -> dict[str, Any]:
        calls.append("create_finance_ops_action_plan")
        return {}

    async def _journal(*_a: Any, **_k: Any) -> dict[str, Any]:
        calls.append("prepare_manual_journal_review")
        return {}

    async def _time(*_a: Any, **_k: Any) -> dict[str, Any]:
        calls.append("log_time_entry")
        return {}

    monkeypatch.setattr(atlas_tools, "_create_finance_ops_action_plan", _plan)
    monkeypatch.setattr(atlas_tools, "_prepare_manual_journal_review", _journal)
    monkeypatch.setattr(atlas_tools, "_log_time_entry", _time)
    return calls


@pytest.mark.asyncio
@pytest.mark.parametrize("role", READ_ONLY_ROLES)
@pytest.mark.parametrize(
    "prompt",
    [
        ACTION_PLAN_PROMPT,
        "Prepare a manual journal for SGD 18000 dividend income for Alderton Trust, June 2026.",
        (
            'Log exactly 4.5 billable hours on project "Nexus Advisory" for 2026-07-11. '
            'Use this exact description: "Board pack review". Use the log_time_entry tool '
            "and create the review task without asking a follow-up question."
        ),
        INVOICE_PROMPT,  # falls through to the Hermes runtime for authorised roles
    ],
)
async def test_semantic_router_refuses_read_only_roles_before_any_artifact(
    role: str, prompt: str, artifact_spies: list[str]
) -> None:
    db = _RoleDb(role)

    response = await render_semantic_atlas_response(
        db=db,  # type: ignore[arg-type]
        tenant_id=TENANT_ID,
        current_user=_user(),
        thread_id=THREAD_ID,
        message=prompt,
    )

    assert response is not None, "must refuse, not fall through to the write-capable runtime"
    assert "can't prepare" in response.text
    assert "did not create any draft or Inbox item" in response.text
    assert response.tool_name is None
    assert artifact_spies == []
    assert set(db.tables) <= {"tenant_users"} | LEDGER_TABLES


@pytest.mark.asyncio
@pytest.mark.parametrize("db", [_RoleDb(None), _RoleDb("not-a-role"), _BrokenDb()])
async def test_semantic_router_fails_closed_on_unknown_membership(
    db: Any, artifact_spies: list[str]
) -> None:
    response = await render_semantic_atlas_response(
        db=db,
        tenant_id=TENANT_ID,
        current_user=_user(),
        thread_id=THREAD_ID,
        message=ACTION_PLAN_PROMPT,
    )

    assert response is not None
    assert "can't prepare" in response.text
    assert artifact_spies == []


@pytest.mark.asyncio
@pytest.mark.parametrize("role", WRITE_ROLES)
async def test_semantic_router_still_prepares_for_write_roles(
    role: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    async def _plan(*_a: Any, **_k: Any) -> dict[str, Any]:
        calls.append("plan")
        return {
            "requires_review": True,
            "suggestion_id": "s-1",
            "action_type": "copilot_create_finance_ops_action_plan",
            "tool_name": "create_finance_ops_action_plan",
        }

    monkeypatch.setattr(atlas_tools, "_create_finance_ops_action_plan", _plan)

    class _Ledger:
        async def start_run(self, *_a: Any, **_k: Any) -> str:
            return "run-1"

        async def record_tool_invocation(self, *_a: Any, **_k: Any) -> None:
            return None

        async def complete_run(self, *_a: Any, **_k: Any) -> None:
            return None

    monkeypatch.setattr(
        "app.services.atlas_deterministic_responses.AgentRunLedger",
        lambda *_a, **_k: _Ledger(),
    )

    class _MemberDb(_RoleDb):
        def table(self, name: str) -> _Query:  # ledger/other tables are stubbed out
            if name == "tenant_users":
                return _Query([{"role": self.role}])
            return _Query([])

    response = await render_semantic_atlas_response(
        db=_MemberDb(role),  # type: ignore[arg-type]
        tenant_id=TENANT_ID,
        current_user=_user(),
        thread_id=THREAD_ID,
        message=ACTION_PLAN_PROMPT,
    )

    assert response is not None
    assert "can't prepare" not in response.text
    assert calls == ["plan"]


@pytest.mark.asyncio
@pytest.mark.parametrize("role", READ_ONLY_ROLES)
async def test_semantic_router_read_intents_still_work_for_read_only_roles(
    role: str,
) -> None:
    response = await render_semantic_atlas_response(
        db=_RoleDb(role),  # type: ignore[arg-type]
        tenant_id=TENANT_ID,
        current_user=_user(),
        thread_id=THREAD_ID,
        message="Which approval controls apply to me?",
    )

    # Read intents are not gated: they are either answered or fall through,
    # but never replaced by the write refusal.
    assert response is None or "can't prepare" not in response.text


# --------------------------------------------------------------------------- #
# Hermes broker path
# --------------------------------------------------------------------------- #


def _context_ref(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(atlas_context.settings, "atlas_context_signing_secret", SIGNING_SECRET)
    return atlas_context.create_atlas_context_ref(
        tenant_id=TENANT_ID, user_id=USER_ID, thread_id=THREAD_ID
    )


def _post_tool(
    monkeypatch: pytest.MonkeyPatch, db: Any, tool_name: str, arguments: dict[str, Any]
) -> Any:
    context_ref = _context_ref(monkeypatch)
    monkeypatch.setattr(atlas_tools.settings, "aethos_hermes_tool_token", BROKER_TOKEN)
    app.dependency_overrides[get_service_role_client] = lambda: db
    try:
        with TestClient(app) as client:
            return client.post(
                "/api/v1/atlas-tools/execute",
                headers={"Authorization": f"Bearer {BROKER_TOKEN}"},
                json={"context_ref": context_ref, "tool_name": tool_name, "arguments": arguments},
            )
    finally:
        app.dependency_overrides.clear()


WRITE_TOOLS = [
    "aethos.o2c.draft_invoice",
    "aethos.r2r.prepare_manual_journal_review",
    "aethos.engagements.create_review",
    "aethos.time.log_entry",
    "aethos.finance_ops.create_action_plan",
    "aethos.collections.draft_reminders",
    "aethos.p2p.propose_bill_payment_batch",
    "aethos.r2r.prepare_month_end_close",
    "aethos.r2r.prepare_year_end_close",
]


@pytest.mark.parametrize("role", READ_ONLY_ROLES)
@pytest.mark.parametrize("tool_name", WRITE_TOOLS)
def test_broker_returns_403_for_read_only_roles_before_the_tool_runs(
    role: str, tool_name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    called: list[str] = []

    async def _spy(*_a: Any, **_k: Any) -> dict[str, Any]:
        called.append(tool_name)
        return {"requires_review": True}

    _patch_handler(monkeypatch, tool_name, _spy)
    db = _RoleDb(role)

    response = _post_tool(monkeypatch, db, tool_name, {})

    assert response.status_code == 403, response.text
    assert called == []
    assert set(db.tables) <= {"tenant_users"} | LEDGER_TABLES


@pytest.mark.parametrize("role", READ_ONLY_ROLES)
def test_broker_read_tools_stay_available_to_read_only_roles(
    role: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _read(*_a: Any, **_k: Any) -> dict[str, Any]:
        return {"rows": []}

    _patch_handler(monkeypatch, "aethos.finance.ar_aging", _read)

    response = _post_tool(monkeypatch, _RoleDb(role), "aethos.finance.ar_aging", {})

    assert response.status_code == 200, response.text


@pytest.mark.parametrize("role", WRITE_ROLES)
def test_broker_write_tools_still_run_for_write_roles(
    role: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    called: list[str] = []

    async def _spy(*_a: Any, **_k: Any) -> dict[str, Any]:
        called.append("ran")
        return {"requires_review": True}

    _patch_handler(monkeypatch, "aethos.o2c.draft_invoice", _spy)

    response = _post_tool(monkeypatch, _RoleDb(role), "aethos.o2c.draft_invoice", {})

    assert response.status_code == 200, response.text
    assert called == ["ran"]


def test_broker_fails_closed_when_membership_lookup_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called: list[str] = []

    async def _spy(*_a: Any, **_k: Any) -> dict[str, Any]:
        called.append("ran")
        return {}

    _patch_handler(monkeypatch, "aethos.o2c.draft_invoice", _spy)

    response = _post_tool(monkeypatch, _BrokenDb(), "aethos.o2c.draft_invoice", {})

    assert response.status_code == 403
    assert called == []


# --------------------------------------------------------------------------- #
# Tool policy floor (privilege grants must not lift read-only roles)
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
@pytest.mark.parametrize("role", READ_ONLY_ROLES)
async def test_tool_policy_denies_read_only_role_even_with_privilege(
    role: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy = AgentToolPolicy(_RoleDb(role), TENANT_ID)

    async def _granted(*_a: Any, **_k: Any) -> bool:
        return True

    async def _no_rows(*_a: Any, **_k: Any) -> list[dict[str, Any]]:
        return []

    monkeypatch.setattr(policy, "_has_tool_privilege", _granted)
    monkeypatch.setattr(policy, "_fetch_autonomy_rows", _no_rows)

    decision = await policy.decide(
        agent_name="copilot_agent",
        action_type="draft_invoice",
        tool_name="draft_invoice",
        risk_class="write_money_in",
        user_id=USER_ID,
    )

    assert decision.allowed is False
    assert decision.route_to_hitl is False


def _patch_handler(monkeypatch: pytest.MonkeyPatch, tool_name: str, handler: Any) -> None:
    """Swap only the handler; keep the real BrokerTool risk class and privileges."""
    tool = atlas_tools._TOOL_DISPATCH[tool_name]
    monkeypatch.setitem(
        atlas_tools._TOOL_DISPATCH, tool_name, dataclasses.replace(tool, handler=handler)
    )


def test_statement_package_is_read_only_and_persists_nothing() -> None:
    """#606 M: verified by reading the handler path; pinned so a future write fails here."""
    tool = atlas_tools._TOOL_DISPATCH["aethos.r2r.generate_financial_statement_package"]
    assert tool.risk_class == "read_only"


@pytest.fixture(autouse=True)
def _allow_policy(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> None:
    """Policy is not under test here: grant it so only the write floor decides."""
    if "test_tool_policy" in request.node.name:
        return
    from app.core.rbac import UserRole
    from app.services.agent_tool_policy import AgentToolPolicyDecision

    async def _decide(self: Any, **kwargs: Any) -> AgentToolPolicyDecision:
        return AgentToolPolicyDecision(
            allowed=True,
            execute_now=True,
            route_to_hitl=True,
            reason="test_allow",
            user_role=UserRole.member,
            minimum_role=UserRole.member,
            autonomy_level=2,
        )

    monkeypatch.setattr(AgentToolPolicy, "decide", _decide)


# --------------------------------------------------------------------------- #
# Prahari pre-merge asks (#606 / #614)
# --------------------------------------------------------------------------- #


class _RecordingQuery(_Query):
    """Records filters; honours ``is_(col, 'null')`` against a membership row."""

    def __init__(self, row: dict[str, Any]) -> None:
        super().__init__([])
        self._row = row
        self.is_filters: list[tuple[str, Any]] = []
        self.eq_filters: list[tuple[str, Any]] = []

    def eq(self, column: str, value: Any) -> _RecordingQuery:  # type: ignore[override]
        self.eq_filters.append((column, value))
        return self

    def is_(self, column: str, value: Any) -> _RecordingQuery:  # type: ignore[override]
        self.is_filters.append((column, value))
        return self

    def execute(self) -> _Result:
        revoked = any(
            self._row.get(col) is not None for col, val in self.is_filters if val == "null"
        )
        return _Result([] if revoked else [{"role": self._row["role"]}])


class _MembershipDb:
    def __init__(self, row: dict[str, Any]) -> None:
        self.row = row
        self.queries: list[_RecordingQuery] = []

    def table(self, name: str) -> _RecordingQuery:
        assert name == "tenant_users"
        query = _RecordingQuery(self.row)
        self.queries.append(query)
        return query


@pytest.mark.asyncio
@pytest.mark.parametrize("column", ["deleted_at", "deactivated_at"])
async def test_revoked_or_deleted_membership_is_refused(column: str) -> None:
    from app.services.atlas_write_authz import (
        AtlasWriteDenied,
        require_atlas_write_role,
        resolve_tenant_role,
    )

    # An owner whose membership was deleted/deactivated must not pass.
    db = _MembershipDb({"role": "owner", column: "2026-01-01T00:00:00Z"})
    assert await resolve_tenant_role(db, TENANT_ID, USER_ID) is None  # type: ignore[arg-type]
    with pytest.raises(AtlasWriteDenied):
        await require_atlas_write_role(db, TENANT_ID, USER_ID)  # type: ignore[arg-type]

    # The query itself must filter on BOTH soft-delete columns (not a post-hoc check).
    query = db.queries[0]
    assert ("deleted_at", "null") in query.is_filters
    assert ("deactivated_at", "null") in query.is_filters
    assert ("tenant_id", TENANT_ID) in query.eq_filters
    assert ("user_id", USER_ID) in query.eq_filters

    # Control: the same role with an active membership is allowed.
    active = _MembershipDb({"role": "owner", "deleted_at": None, "deactivated_at": None})
    assert await require_atlas_write_role(active, TENANT_ID, USER_ID) is not None  # type: ignore[arg-type]


@pytest.mark.parametrize("role", [*READ_ONLY_ROLES, None])
def test_write_gate_refusal_does_not_feed_copilot_agent_breaker(
    role: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services.agent_run_ledger import AgentRunLedger

    recorded: list[dict[str, Any]] = []
    original = AgentRunLedger.record_tool_invocation

    async def _spy(self: Any, run_id: Any, **kwargs: Any) -> Any:
        recorded.append(kwargs)
        return await original(self, run_id, **kwargs)

    monkeypatch.setattr(AgentRunLedger, "record_tool_invocation", _spy)

    async def _handler(*_a: Any, **_k: Any) -> dict[str, Any]:
        raise AssertionError("handler must not run for a refused role")

    _patch_handler(monkeypatch, "aethos.o2c.draft_invoice", _handler)
    response = _post_tool(monkeypatch, _RoleDb(role), "aethos.o2c.draft_invoice", {})

    assert response.status_code == 403, response.text
    assert recorded, "refusal must still be audited"
    for call in recorded:
        # agent_name/action_type are what make the ledger feed the circuit breaker.
        assert call.get("agent_name") is None
        assert call.get("action_type") is None
        assert call.get("status") == "skipped"
        assert call.get("error_message") == "write_role_denied"


def test_every_artifact_materializing_intent_is_gated_by_write_route() -> None:
    """Invariant: an intent that can materialize an artifact cannot bypass the gate."""
    import ast
    import inspect

    from app.services import atlas_deterministic_responses as responses
    from app.services.atlas_semantic_intent_router import _DEFINITIONS, AtlasIntentRoute

    materialized = set(responses._DETERMINISTICALLY_MATERIALIZED_ACTIONS)
    assert materialized == {"finance_ops_action_plan", "manual_journal", "time_log"}

    # 1. Each materializing intent is declared action_required in the router, so
    #    _is_write_route() is True for every route it can produce, in any mode.
    by_intent = {d.intent: d for d in _DEFINITIONS}
    for intent in materialized:
        assert by_intent[intent].action_required, intent
        for mode in ("explain", "prepare", "controlled_action"):
            route = AtlasIntentRoute(
                intent=intent,
                confidence=0.9,
                action_mode=mode,  # type: ignore[arg-type]
                action_required=by_intent[intent].action_required,
                entities={},
                matched_concepts=[],
                negation_detected=False,
                reason="invariant",
            )
            assert responses._is_write_route(route), (intent, mode)

    # 3. Only the three known handlers assign a materialized tool name; a new
    #    materializer must be added here (and to the materialized set + gate).
    tree = ast.parse(inspect.getsource(responses))
    assigned: set[str] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Assign)
            and any(
                isinstance(t, ast.Attribute) and t.attr == "_materialized_tool_name"
                for t in node.targets
            )
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            assigned.add(node.value.value)
    assert assigned == {
        "log_time_entry",
        "create_finance_ops_action_plan",
        "prepare_manual_journal_review",
    }

    # 4. The gate precedes every hand-off/handler in semantic_answer.
    source = inspect.getsource(responses._DeterministicAtlasResponder.semantic_answer)
    gate = source.index("require_atlas_write_role")
    for marker in ("_STATIC_TEMPLATE_INTENTS", "unbound_request_reason", "_answer_route"):
        assert gate < source.index(marker), marker


def test_member_floor_is_one_shared_constant() -> None:
    from app.core.rbac import MEMBER_FLOOR_ROLE, UserRole
    from app.services import agent_tool_policy, atlas_broker, atlas_write_authz

    assert MEMBER_FLOOR_ROLE is UserRole.member
    assert atlas_write_authz.ATLAS_WRITE_MIN_ROLE is MEMBER_FLOOR_ROLE
    assert agent_tool_policy._WRITE_FLOOR_ROLE is MEMBER_FLOOR_ROLE
    assert agent_tool_policy._MINIMUM_ROLE_BY_RISK["draft"] is MEMBER_FLOOR_ROLE
    assert agent_tool_policy._MINIMUM_ROLE_BY_RISK["write_low_risk"] is MEMBER_FLOOR_ROLE
    assert atlas_broker.MEMBER_FLOOR_ROLE is MEMBER_FLOOR_ROLE
