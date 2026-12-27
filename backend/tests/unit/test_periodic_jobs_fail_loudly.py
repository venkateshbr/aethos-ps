"""#626 (FA7b) — a periodic job that records errors must end as Failed.

R2R-02: `fx_refresh_worker` logged a failed upsert, returned
``{"updated": 0, "errors": [...]}`` and the queue showed Success, so rates
stayed at the May seed for months. PSA-10: `project_health_worker` logged
"failed to fetch …" (without the exception) and reported success with zero
alerts. Both now finish their sweep, then raise.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.agents.base import AgentDeps
from app.workers import fx_refresh, project_health_worker
from app.workers.job_errors import PeriodicJobError

pytestmark = pytest.mark.unit

RATES = {"GBP": 0.79, "SGD": 1.34, "INR": 83.1, "AUD": 1.52}


# --------------------------------------------------------------------------
# fx_refresh_worker
# --------------------------------------------------------------------------


def _fx_db(*, existing: list[dict] | None = None, upsert_error: Exception | None = None):
    db = MagicMock()
    table = db.table.return_value
    table.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = (
        existing or []
    )
    upsert_execute = table.upsert.return_value.execute
    if upsert_error is not None:
        upsert_execute.side_effect = upsert_error
    else:
        upsert_execute.return_value.data = None
    return db


class _FakeAsyncClient:
    def __init__(self, *, payload: dict | None = None, error: Exception | None = None) -> None:
        self._payload = payload
        self._error = error

    async def __aenter__(self) -> _FakeAsyncClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def get(self, *_a: Any, **_k: Any) -> MagicMock:
        if self._error is not None:
            raise self._error
        response = MagicMock()
        response.json.return_value = self._payload
        return response


def _patch_fx(monkeypatch: pytest.MonkeyPatch, db: MagicMock, client: _FakeAsyncClient) -> None:
    monkeypatch.setattr(fx_refresh, "get_service_role_client", lambda: db)
    monkeypatch.setattr(fx_refresh.httpx, "AsyncClient", lambda **_k: client)


@pytest.mark.asyncio
async def test_fx_refresh_raises_when_the_upsert_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _fx_db(upsert_error=RuntimeError("Could not find the 'fetched_at' column of 'fx_rates'"))
    _patch_fx(monkeypatch, db, _FakeAsyncClient(payload={"rates": RATES}))

    with pytest.raises(PeriodicJobError) as exc_info:
        await fx_refresh.fx_refresh_worker.func(0)

    assert "fetched_at" in str(exc_info.value)
    assert exc_info.value.summary["updated"] == 0


@pytest.mark.asyncio
async def test_fx_refresh_raises_when_the_rate_api_is_unreachable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = _fx_db()
    _patch_fx(monkeypatch, db, _FakeAsyncClient(error=httpx.ConnectError("no route")))

    with pytest.raises(PeriodicJobError):
        await fx_refresh.fx_refresh_worker.func(0)
    db.table.return_value.upsert.assert_not_called()


@pytest.mark.asyncio
async def test_fx_refresh_raises_on_an_empty_rates_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_fx(monkeypatch, _fx_db(), _FakeAsyncClient(payload={"rates": {}}))

    with pytest.raises(PeriodicJobError):
        await fx_refresh.fx_refresh_worker.func(0)


@pytest.mark.asyncio
async def test_fx_refresh_saves_what_it_can_then_raises_for_a_missing_currency(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = _fx_db()
    partial = {k: v for k, v in RATES.items() if k != "INR"}
    _patch_fx(monkeypatch, db, _FakeAsyncClient(payload={"rates": partial}))

    with pytest.raises(PeriodicJobError) as exc_info:
        await fx_refresh.fx_refresh_worker.func(0)

    db.table.return_value.upsert.assert_called_once()
    assert "INR" in str(exc_info.value)
    assert exc_info.value.summary["updated"] > 0


@pytest.mark.asyncio
async def test_fx_refresh_returns_normally_when_nothing_went_wrong(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_fx(monkeypatch, _fx_db(), _FakeAsyncClient(payload={"rates": RATES}))

    summary = await fx_refresh.fx_refresh_worker.func(0)

    assert summary["errors"] == []
    assert summary["updated"] > 0


@pytest.mark.asyncio
async def test_fx_refresh_skip_when_already_refreshed_is_not_a_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_fx(monkeypatch, _fx_db(existing=[{"id": "x"}]), _FakeAsyncClient(payload={}))

    summary = await fx_refresh.fx_refresh_worker.func(0)

    assert summary["errors"] == []


# --------------------------------------------------------------------------
# project_health_agent / project_health_worker
# --------------------------------------------------------------------------


def _deps(db: MagicMock | None = None) -> AgentDeps:
    return AgentDeps(tenant_id="tenant-1", user_id=None, db=db or MagicMock())


@pytest.mark.parametrize(
    "helper_name",
    ["_fetch_engagement_sync", "_fetch_billing_terms_sync", "_fetch_engagement_invoices_sync"],
)
def test_agent_fetch_failure_logs_the_exception_and_is_recorded(
    helper_name: str, caplog: pytest.LogCaptureFixture
) -> None:
    from app.agents import project_health_agent as agent

    db = MagicMock()
    db.table.side_effect = RuntimeError("column engagements.rate_card_id does not exist")
    errors: list[str] = []

    with caplog.at_level(logging.WARNING):
        result = getattr(agent, helper_name)(_deps(db), "eng-1", errors)

    assert not result  # still degrades to an empty value
    assert len(errors) == 1 and "rate_card_id does not exist" in errors[0]
    assert "rate_card_id does not exist" in caplog.text


@pytest.mark.asyncio
async def test_process_project_records_a_failed_check_and_keeps_going() -> None:
    db = MagicMock()
    db.table.side_effect = RuntimeError("DB connection lost")
    errors: list[str] = []
    project = {"id": str(uuid.uuid4()), "name": "Theta", "status": "active"}

    written = await project_health_worker._process_project(project, _deps(db), errors)

    assert written == 0
    assert len(errors) == 1 and "DB connection lost" in errors[0]


@pytest.mark.asyncio
async def test_process_project_records_a_failed_suggestion_write() -> None:
    project_id = str(uuid.uuid4())
    alert = MagicMock(alert_type="BUDGET_BURN_WARNING", project_id=project_id, confidence=0.9)
    errors: list[str] = []

    with (
        patch.object(
            project_health_worker, "check_project_health", AsyncMock(return_value=[alert])
        ),
        patch.object(project_health_worker, "_is_duplicate_alert", return_value=False),
        patch.object(
            project_health_worker,
            "write_agent_suggestion",
            AsyncMock(side_effect=RuntimeError("hitl_tasks insert rejected")),
        ),
    ):
        written = await project_health_worker._process_project(
            {"id": project_id, "name": "Theta"}, _deps(), errors
        )

    assert written == 0
    assert len(errors) == 1 and "hitl_tasks insert rejected" in errors[0]


def _sweep(monkeypatch: pytest.MonkeyPatch, run_checks: Any) -> tuple[list[dict], list[str]]:
    """Run the daily sweep over two tenants; return (finished runs, tenants seen)."""
    finished: list[dict] = []
    seen: list[str] = []

    async def _checks(projects: list[dict], deps: AgentDeps, errors: list[str]) -> int:
        seen.append(deps.tenant_id)
        return await run_checks(deps.tenant_id, errors)

    db = MagicMock()
    tenants = [{"id": "tenant-1"}, {"id": "tenant-2"}]
    monkeypatch.setattr(project_health_worker, "get_service_role_client", lambda: db)
    monkeypatch.setattr(
        project_health_worker, "filter_tenants_with_write_access", lambda _rows: tenants
    )
    monkeypatch.setattr(project_health_worker, "_fetch_active_projects", lambda *_a: [{"id": "p"}])
    monkeypatch.setattr(project_health_worker, "start_workflow_run", lambda *_a, **k: k["tenant_id"])
    monkeypatch.setattr(
        project_health_worker,
        "finish_workflow_run",
        lambda _db, workflow_id, **k: finished.append({"tenant": workflow_id, **k}),
    )
    monkeypatch.setattr(project_health_worker, "_run_tenant_checks", _checks)
    return finished, seen


def test_sweep_with_check_errors_finishes_every_tenant_then_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run_checks(tenant_id: str, errors: list[str]) -> int:
        if tenant_id == "tenant-1":
            errors.append("project p: failed to fetch billing terms: boom")
        return 1

    finished, seen = _sweep(monkeypatch, run_checks)

    with pytest.raises(PeriodicJobError) as exc_info:
        project_health_worker.run_project_health_checks.func(0)

    assert seen == ["tenant-1", "tenant-2"], "one tenant's errors must not stop the sweep"
    by_tenant = {row["tenant"]: row for row in finished}
    assert by_tenant["tenant-1"]["status"] == "failed"
    assert "boom" in by_tenant["tenant-1"]["error_message"]
    assert by_tenant["tenant-2"]["status"] == "waiting_on_human"
    assert "boom" in str(exc_info.value)
    assert exc_info.value.summary["tenants_checked"] == 2
    assert exc_info.value.summary["total_alerts_created"] == 2


def test_sweep_where_a_tenant_crashes_still_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    async def run_checks(tenant_id: str, errors: list[str]) -> int:
        if tenant_id == "tenant-1":
            raise RuntimeError("tenant sweep exploded")
        return 0

    finished, seen = _sweep(monkeypatch, run_checks)

    with pytest.raises(PeriodicJobError) as exc_info:
        project_health_worker.run_project_health_checks.func(0)

    assert seen == ["tenant-1", "tenant-2"]
    assert "tenant sweep exploded" in str(exc_info.value)
    by_tenant = {row["tenant"]: row for row in finished}
    assert by_tenant["tenant-1"]["status"] == "failed"
    assert by_tenant["tenant-2"]["status"] == "succeeded"


def test_clean_sweep_returns_normally(monkeypatch: pytest.MonkeyPatch) -> None:
    async def run_checks(_tenant_id: str, _errors: list[str]) -> int:
        return 0

    _sweep(monkeypatch, run_checks)

    assert project_health_worker.run_project_health_checks.func(0) == {
        "total_alerts_created": 0,
        "tenants_checked": 2,
    }
