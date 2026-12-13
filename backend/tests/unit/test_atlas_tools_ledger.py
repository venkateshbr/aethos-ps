"""#606: Hermes broker calls leave one metadata-only ledger row, via one writer.

Exercises the real ``dispatch_broker_tool`` + ``AgentRunLedger`` against a
recording fake DB (no network). The handler is the only mocked layer.
"""

from __future__ import annotations

import logging
import re
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app.api.v1.endpoints import atlas_tools
from app.core.rbac import UserRole
from app.services import atlas_write_authz
from app.services.agent_circuit_breaker import AgentCircuitBreaker
from app.services.agent_run_ledger import AUDIT_LEDGER_WRITE_FAILED, AgentRunLedger
from app.services.agents_service import (
    FINANCE_OPS_CONTROL_ROOM_MIN_ROLE,
    FINANCE_OPS_RUN_CHECK_MIN_ROLE,
)
from app.services.atlas_context import AtlasToolContext
from app.services.operational_telemetry import telemetry
from app.services.security_service import SecurityService

pytestmark = pytest.mark.unit

TENANT = "11111111-1111-1111-1111-111111111111"
OTHER_TENANT = "99999999-9999-9999-9999-999999999999"
USER = "22222222-2222-2222-2222-222222222222"
RUN_CHECK = "aethos.finance_ops.run_check"
DRAFT_REMINDERS = "aethos.collections.draft_reminders"


class _Table:
    def __init__(self, db: _RecordingDb, name: str) -> None:
        self.db, self.name = db, name
        self.row: dict[str, Any] | None = None
        self.patch: dict[str, Any] | None = None

    def insert(self, row: dict[str, Any]) -> _Table:
        self.row = row
        return self

    def update(self, patch: dict[str, Any]) -> _Table:
        self.patch = patch
        return self

    def __getattr__(self, _name: str) -> Any:
        # select/eq/in_/... filters: autonomy-control reads return no rows.
        return lambda *a, **k: self

    def execute(self) -> SimpleNamespace:
        if self.db.fail_tables and self.name in self.db.fail_tables:
            raise RuntimeError("ledger outage")
        if self.row is not None:
            self.db.inserts.append((self.name, self.row))
            return SimpleNamespace(data=[{"id": "run-1", **self.row}])
        if self.patch is not None:
            self.db.updates.append((self.name, self.patch))
        return SimpleNamespace(data=[])


class _RecordingDb:
    def __init__(self, fail_tables: set[str] | None = None) -> None:
        self.inserts: list[tuple[str, dict[str, Any]]] = []
        self.updates: list[tuple[str, dict[str, Any]]] = []
        self.fail_tables = fail_tables

    def table(self, name: str) -> _Table:
        return _Table(self, name)

    def tool_rows(self) -> list[dict[str, Any]]:
        return [row for name, row in self.inserts if name == "agent_tool_invocations"]


def _perms(grants: list[str]) -> SimpleNamespace:
    return SimpleNamespace(legacy_role="admin", privilege_codes=grants, must_change_password=False)


@pytest.fixture
def broker(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    context = AtlasToolContext(TENANT, USER, "thread", "atlas_tools:read", 0, "nonce")
    monkeypatch.setattr(atlas_tools, "verify_atlas_context_ref", lambda *a, **k: context)
    lookup = AsyncMock()
    membership = AsyncMock(return_value={"role": "admin"})
    monkeypatch.setattr(SecurityService, "effective_permissions", lookup)
    monkeypatch.setattr(SecurityService, "tenant_user_membership", membership)
    monkeypatch.setattr(atlas_write_authz, "_lookup_role_sync", lambda *_a: "admin")  # write floor
    breaker = AsyncMock()
    monkeypatch.setattr(AgentCircuitBreaker, "record_tool_result", breaker)
    return SimpleNamespace(context=context, lookup=lookup, membership=membership, breaker=breaker)


def _grant(broker: SimpleNamespace, tool_name: str, *, role: str = "admin") -> None:
    tool = atlas_tools._TOOL_DISPATCH[tool_name]
    base = {"read_only": "atlas.tools.read", "write_money_in": "atlas.tools.execute_money_in"}[
        tool.risk_class
    ]
    broker.lookup.return_value = _perms([base, *tool.privileges])
    broker.membership.return_value = {"role": role}


def _set_handler(monkeypatch: pytest.MonkeyPatch, tool_name: str, handler: Any) -> Any:
    entry = atlas_tools._TOOL_DISPATCH[tool_name]
    monkeypatch.setitem(atlas_tools._TOOL_DISPATCH, tool_name, replace(entry, handler=handler))
    return handler


async def _execute(db: _RecordingDb, tool_name: str, arguments: dict[str, Any] | None = None):
    return await atlas_tools.execute_atlas_tool(
        atlas_tools.AtlasToolExecuteRequest(
            context_ref="ctx", tool_name=tool_name, arguments=arguments or {}
        ),
        _auth=None,
        db=db,
    )


def test_run_check_is_registered_as_read_only_broker_tool() -> None:
    tool = atlas_tools._TOOL_DISPATCH[RUN_CHECK]
    assert tool.risk_class == "read_only"
    assert tool.policy_tool == "run_finance_ops_check"
    assert tool.minimum_role == FINANCE_OPS_RUN_CHECK_MIN_ROLE
    assert set(tool.privileges) == set(atlas_tools._CONTROL_ROOM_READ) | {
        "reports.read",
        "invoices.read",
        "bills.read",
    }


@pytest.mark.asyncio
async def test_single_writer_one_run_and_policy_tool_name_with_summary_only(
    monkeypatch: pytest.MonkeyPatch, broker: SimpleNamespace
) -> None:
    _grant(broker, DRAFT_REMINDERS)
    erp_rows = [{"client": "ACME Pty", "amount": "1000.00"}] * 3
    _set_handler(
        monkeypatch,
        DRAFT_REMINDERS,
        AsyncMock(
            return_value={"requires_review": True, "created_review_tasks": 2, "rows": erp_rows}
        ),
    )
    db = _RecordingDb()

    await _execute(db, DRAFT_REMINDERS, {"minimum_days_overdue": 30, "limit": 10})

    assert [n for n, _ in db.inserts].count("agent_runs") == 1  # one writer, one run
    (row,) = db.tool_rows()
    assert row["tool_name"] == "draft_collection_reminders"
    assert row["status"] == "skipped"
    assert row["output_snapshot"] == {"requires_review": True, "created_review_tasks": 2}
    assert row["input_snapshot"] == {"minimum_days_overdue": 30, "limit": 10}
    assert "ACME" not in str(row)  # no ERP output persisted, only hashes
    assert row["output_hash"] and row["input_hash"]
    assert db.updates[-1][1]["status"] == "succeeded"  # review-routed is not a failed run
    broker.breaker.assert_not_awaited()


@pytest.mark.asyncio
async def test_run_check_summary_keeps_sections_not_rows(
    monkeypatch: pytest.MonkeyPatch, broker: SimpleNamespace
) -> None:
    _grant(broker, RUN_CHECK)
    _set_handler(
        monkeypatch,
        RUN_CHECK,
        AsyncMock(
            return_value={
                "finance_ops_check": True,
                "read_only_findings": {"ar": [{"c": "x"}], "ap": [], "wip": {}},
                "recommended_actions": [{"a": 1}, {"a": 2}],
            }
        ),
    )
    db = _RecordingDb()
    await _execute(db, RUN_CHECK, {"period": "2026-06", "limit": 5})

    (row,) = db.tool_rows()
    assert row["tool_name"] == "run_finance_ops_check"
    assert row["status"] == "succeeded"
    assert row["input_snapshot"] == {"period": "2026-06", "limit": 5}
    assert row["output_snapshot"] == {
        "finance_ops_check": True,
        "finding_sections": ["ap", "ar", "wip"],
        "recommended_action_count": 2,
    }
    broker.breaker.assert_not_awaited()  # only genuine failures feed the breaker


@pytest.mark.asyncio
async def test_foreign_tenant_id_in_arguments_is_ignored(
    monkeypatch: pytest.MonkeyPatch, broker: SimpleNamespace
) -> None:
    _grant(broker, RUN_CHECK)
    seen: dict[str, Any] = {}

    class _Agent:
        def __init__(self, deps: Any) -> None:
            seen["deps"] = deps

        async def _execute_tool_with_policy(self, name: str, tool_input: dict[str, Any]):
            seen["name"], seen["input"] = name, tool_input
            return {"finance_ops_check": True}

    monkeypatch.setattr(atlas_tools, "CopilotAgent", _Agent)
    db = _RecordingDb()

    await _execute(
        db,
        RUN_CHECK,
        {"tenant_id": OTHER_TENANT, "user_id": OTHER_TENANT, "limit": 3, "period": "2026-06"},
    )

    assert seen["deps"].tenant_id == TENANT
    assert seen["deps"].user_id == USER
    assert seen["name"] == "run_finance_ops_check"
    assert seen["input"] == {"limit": 3, "period": "2026-06"}
    assert {row["tenant_id"] for _, row in db.inserts} == {TENANT}
    (row,) = db.tool_rows()
    assert OTHER_TENANT not in str(row["input_snapshot"])
    assert broker.lookup.await_args.args == (USER,)


@pytest.mark.asyncio
async def test_policy_denial_is_skipped_and_never_trips_the_breaker(
    monkeypatch: pytest.MonkeyPatch, broker: SimpleNamespace
) -> None:
    _grant(broker, RUN_CHECK)
    denied = {"error": "role too low", "policy_denied": True, "tool_name": "run_finance_ops_check"}
    _set_handler(monkeypatch, RUN_CHECK, AsyncMock(return_value=denied))
    db = _RecordingDb()

    for _ in range(5):  # well past the default threshold of 3
        with pytest.raises(HTTPException) as exc:
            await _execute(db, RUN_CHECK)
        assert exc.value.status_code == 403

    assert [row["status"] for row in db.tool_rows()] == ["skipped"] * 5
    assert all(c.kwargs.get("status") != "failed" for c in broker.breaker.await_args_list)
    # The ledger passes no agent/action to the breaker for skipped outcomes at all.
    broker.breaker.assert_not_awaited()


@pytest.mark.asyncio
async def test_validation_error_and_unavailable_tool_never_feed_the_breaker(
    monkeypatch: pytest.MonkeyPatch, broker: SimpleNamespace
) -> None:
    _grant(broker, RUN_CHECK)
    _set_handler(
        monkeypatch, RUN_CHECK, AsyncMock(side_effect=HTTPException(422, detail="bad period"))
    )
    db = _RecordingDb()
    with pytest.raises(HTTPException):
        await _execute(db, RUN_CHECK, {"period": "nope"})
    with pytest.raises(HTTPException) as exc:
        await _execute(db, "aethos.not.a.tool")
    assert exc.value.status_code == 404
    broker.breaker.assert_not_awaited()


@pytest.mark.asyncio
async def test_genuine_errors_and_exceptions_still_count(
    monkeypatch: pytest.MonkeyPatch, broker: SimpleNamespace
) -> None:
    _grant(broker, RUN_CHECK)
    db = _RecordingDb()
    _set_handler(monkeypatch, RUN_CHECK, AsyncMock(return_value={"error": "report query failed"}))
    await _execute(db, RUN_CHECK)
    _set_handler(monkeypatch, RUN_CHECK, AsyncMock(side_effect=RuntimeError("boom")))
    with pytest.raises(RuntimeError):
        await _execute(db, RUN_CHECK)

    assert [row["status"] for row in db.tool_rows()] == ["failed", "failed"]
    assert [c.kwargs["status"] for c in broker.breaker.await_args_list] == ["failed", "failed"]
    assert broker.breaker.await_args.kwargs["action_type"] == "copilot_run_finance_ops_check"


@pytest.mark.asyncio
async def test_ledger_outage_does_not_fail_the_call_and_is_alertable(
    monkeypatch: pytest.MonkeyPatch, broker: SimpleNamespace, caplog: pytest.LogCaptureFixture
) -> None:
    _grant(broker, RUN_CHECK)
    _set_handler(monkeypatch, RUN_CHECK, AsyncMock(return_value={"finance_ops_check": True}))
    telemetry.reset()
    db = _RecordingDb(fail_tables={"agent_runs", "agent_tool_invocations"})

    with caplog.at_level(logging.ERROR, logger="app.services.agent_run_ledger"):
        response = await _execute(db, RUN_CHECK)

    assert response.result == {"finance_ops_check": True}
    errors = [r for r in caplog.records if r.getMessage() == AUDIT_LEDGER_WRITE_FAILED]
    assert errors and all(r.levelno == logging.ERROR for r in errors)
    assert {r.ledger_stage for r in errors} >= {"start_run", "record_tool_invocation"}
    counts = {
        row["worker_name"]: row["count"] for row in telemetry.snapshot()["background_failures"]
    }
    assert counts["audit_ledger_write"] >= 2


@pytest.mark.asyncio
async def test_unserialisable_payload_is_guarded_not_raised(
    caplog: pytest.LogCaptureFixture,
) -> None:
    circular: dict[str, Any] = {}
    circular["self"] = circular
    ledger = AgentRunLedger(_RecordingDb(), TENANT)

    with caplog.at_level(logging.ERROR, logger="app.services.agent_run_ledger"):
        started = await ledger.start_run(agent_name="a", trigger_type="t", input_payload=circular)
        await ledger.record_tool_invocation(
            "run-1",
            tool_name="t",
            risk_class="read_only",
            input_payload=circular,
            output_payload=None,
            status="failed",
        )
        await ledger.complete_run("run-1", status="failed", output_payload=circular)

    assert started is None
    assert [r.getMessage() for r in caplog.records].count(AUDIT_LEDGER_WRITE_FAILED) == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["approver", "manager", "admin", "owner"])
async def test_run_check_allowed_for_approver_and_above_with_one_succeeded_row(
    monkeypatch: pytest.MonkeyPatch, broker: SimpleNamespace, role: str
) -> None:
    _grant(broker, RUN_CHECK, role=role)
    handler = _set_handler(monkeypatch, RUN_CHECK, AsyncMock(return_value={"finance_ops_check": 1}))
    db = _RecordingDb()

    response = await _execute(db, RUN_CHECK)

    assert response.result == {"finance_ops_check": 1}
    handler.assert_awaited_once()
    (row,) = db.tool_rows()
    assert row["tool_name"] == "run_finance_ops_check"
    assert row["status"] == "succeeded"
    broker.breaker.assert_not_awaited()


def test_run_check_has_its_own_floor_and_control_room_floor_is_unchanged() -> None:
    assert FINANCE_OPS_RUN_CHECK_MIN_ROLE == UserRole.approver
    assert FINANCE_OPS_CONTROL_ROOM_MIN_ROLE == UserRole.manager
    assert atlas_tools._TOOL_DISPATCH[RUN_CHECK].minimum_role == UserRole.approver
    control_room = atlas_tools._TOOL_DISPATCH["aethos.finance_ops.control_room"]
    assert control_room.minimum_role == FINANCE_OPS_CONTROL_ROOM_MIN_ROLE
    # Only this one tool moved: every other floored tool keeps its previous floor.
    floors = {
        name: tool.minimum_role
        for name, tool in atlas_tools._TOOL_DISPATCH.items()
        if tool.minimum_role is not None
    }
    assert floors == {
        "aethos.finance_ops.control_room": UserRole.manager,
        "aethos.operational_health.read_pack": UserRole.admin,
        "aethos.configuration_telemetry.read_pack": UserRole.admin,
        RUN_CHECK: UserRole.approver,
    }


def test_seeded_finance_approver_holds_every_privilege_run_check_requires() -> None:
    migration = (
        Path(__file__).resolve().parents[2]
        / "supabase/migrations/0096_dynamics_style_security_catalog.sql"
    )
    pairs = set(re.findall(r"\('([a-z_]+)', '([a-z._]+)'\)", migration.read_text()))
    duties = {duty for role, duty in pairs if role == "finance_approver"}
    granted = {priv for duty, priv in pairs if duty in duties and "." in priv}
    needed = set(atlas_tools._TOOL_DISPATCH[RUN_CHECK].privileges) | {"atlas.tools.read"}
    assert needed <= granted, sorted(needed - granted)


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["viewer", "auditor", "employee"])
async def test_run_check_denied_below_minimum_role_even_with_every_grant(
    monkeypatch: pytest.MonkeyPatch, broker: SimpleNamespace, role: str
) -> None:
    _grant(broker, RUN_CHECK, role=role)
    handler = _set_handler(monkeypatch, RUN_CHECK, AsyncMock(return_value={"x": 1}))
    db = _RecordingDb()

    with pytest.raises(HTTPException) as exc:
        await _execute(db, RUN_CHECK)

    assert exc.value.status_code == 403
    handler.assert_not_awaited()
    (row,) = db.tool_rows()
    assert row["status"] == "skipped"
    assert row["error_message"] == "insufficient_membership_role"
    broker.breaker.assert_not_awaited()
