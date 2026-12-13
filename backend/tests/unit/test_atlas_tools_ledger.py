"""#606: Hermes broker tool calls must leave agent_runs / agent_tool_invocations rows."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from app.api.v1.endpoints import atlas_tools

pytestmark = pytest.mark.unit

TENANT_ID = "11111111-1111-1111-1111-111111111111"
USER_ID = "22222222-2222-2222-2222-222222222222"


class _Table:
    def __init__(self, db: _RecordingDb, name: str) -> None:
        self.db = db
        self.name = name
        self.row: dict[str, Any] | None = None
        self.patch: dict[str, Any] | None = None

    def insert(self, row: dict[str, Any]) -> _Table:
        self.row = row
        return self

    def update(self, patch: dict[str, Any]) -> _Table:
        self.patch = patch
        return self

    def eq(self, *_: Any) -> _Table:
        return self

    def execute(self) -> SimpleNamespace:
        if self.row is not None:
            self.db.inserts.append((self.name, self.row))
            return SimpleNamespace(data=[{"id": "run-1", **self.row}])
        if self.patch is not None:
            self.db.updates.append((self.name, self.patch))
        return SimpleNamespace(data=[])


class _RecordingDb:
    def __init__(self) -> None:
        self.inserts: list[tuple[str, dict[str, Any]]] = []
        self.updates: list[tuple[str, dict[str, Any]]] = []

    def table(self, name: str) -> _Table:
        return _Table(self, name)


def _context() -> Any:
    return SimpleNamespace(tenant_id=TENANT_ID, user_id=USER_ID)


def _patch_agent(monkeypatch: pytest.MonkeyPatch, result: dict[str, Any] | Exception) -> None:
    class _Agent:
        def __init__(self, deps: object) -> None:
            pass

        async def _execute_tool_with_policy(self, tool_name: str, tool_input: dict[str, Any]):
            if isinstance(result, Exception):
                raise result
            return result

    monkeypatch.setattr(atlas_tools, "CopilotAgent", _Agent)


def _tool_rows(db: _RecordingDb) -> list[dict[str, Any]]:
    return [row for name, row in db.inserts if name == "agent_tool_invocations"]


@pytest.mark.asyncio
async def test_review_routed_broker_call_is_ledgered_as_skipped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_agent(monkeypatch, {"requires_review": True, "created_review_tasks": 2})
    db = _RecordingDb()

    out = await atlas_tools._draft_collection_reminders(
        db, _context(), {"minimum_days_overdue": 30, "limit": 10}
    )

    assert out["created_review_tasks"] == 2
    assert [name for name, _ in db.inserts].count("agent_runs") == 1
    (row,) = _tool_rows(db)
    assert row["tool_name"] == "draft_collection_reminders"
    assert row["status"] == "skipped"
    assert row["output_snapshot"]["created_review_tasks"] == 2
    assert row["input_snapshot"]["minimum_days_overdue"] == 30
    assert db.updates[-1][1]["status"] == "succeeded"


@pytest.mark.asyncio
async def test_successful_broker_call_is_ledgered_as_succeeded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_agent(monkeypatch, {"generated_statement_package": True})
    db = _RecordingDb()

    await atlas_tools._generate_financial_statement_package(
        db, _context(), {"period_start": "2026-06"}
    )

    (row,) = _tool_rows(db)
    assert row["tool_name"] == "generate_financial_statement_package"
    assert row["status"] == "succeeded"
    assert row["input_snapshot"]["period_start"] == "2026-06"


@pytest.mark.asyncio
async def test_run_check_broker_tool_is_registered_and_ledgered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_agent(monkeypatch, {"finance_ops_check": True, "read_only_findings": {}})
    db = _RecordingDb()

    assert "aethos.finance_ops.run_check" in atlas_tools._TOOL_DISPATCH
    await atlas_tools._TOOL_DISPATCH["aethos.finance_ops.run_check"](
        db, _context(), {"period": "2026-06", "limit": 5}
    )

    (row,) = _tool_rows(db)
    assert row["tool_name"] == "run_finance_ops_check"
    assert row["status"] == "succeeded"
    assert row["input_snapshot"] == {"limit": 5, "period": "2026-06"}


@pytest.mark.asyncio
async def test_failed_broker_call_is_ledgered_and_reraised(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_agent(monkeypatch, RuntimeError("boom"))
    db = _RecordingDb()

    with pytest.raises(RuntimeError):
        await atlas_tools._draft_collection_reminders(db, _context(), {})

    (row,) = _tool_rows(db)
    assert row["status"] == "failed"
    assert db.updates[-1][1]["status"] == "failed"
