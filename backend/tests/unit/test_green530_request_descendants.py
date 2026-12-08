"""Offline real call-chain ownership checks for the paired green request gate."""

import asyncio
from threading import Event
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app import green530
from app.api.v1.endpoints import atlas_tools
from app.core.stream_lifecycle import PairedThreadPool
from app.repositories.chat_repo import ChatRepository
from app.services.agent_run_ledger import AgentRunLedger


@pytest.mark.parametrize("path", ["web_message", "broker_ledger", "finance_snapshot_tail"])
async def test_cancelled_request_keeps_actual_db_offload_owned_until_completion(
    monkeypatch: pytest.MonkeyPatch, path: str,
) -> None:
    loop = asyncio.get_running_loop()
    pool = PairedThreadPool(max_workers=3)
    loop.set_default_executor(pool)
    entered, release, finished = Event(), Event(), Event()
    db = Mock()

    def execute() -> SimpleNamespace:
        entered.set()
        try:
            assert release.wait(3)
            return SimpleNamespace(data=[])
        finally:
            finished.set()

    db.table.return_value.insert.return_value.execute.side_effect = execute
    db.table.return_value.select.return_value.eq.return_value.is_.return_value.eq.return_value.order.return_value.range.return_value.execute.side_effect = execute
    repo = ChatRepository(db, "tenant")
    repo._touch_thread = Mock()
    monkeypatch.setattr(atlas_tools, "_ar_aging", AsyncMock(return_value={}))
    monkeypatch.setattr(atlas_tools, "_ap_aging", AsyncMock(return_value={}))
    monkeypatch.setattr(atlas_tools, "_wip", AsyncMock(return_value=[]))

    async def call_path() -> None:
        if path == "web_message":
            await repo.create_message("thread", "assistant", "synthetic")
        elif path == "broker_ledger":
            await AgentRunLedger(db, "tenant").start_run(agent_name="fixture", trigger_type="fixture")
        else:
            await atlas_tools._finance_ops_snapshot(db, SimpleNamespace(tenant_id="tenant"), {})

    async def app(scope: dict, receive: object, send: object) -> None:
        await call_path()

    ready = asyncio.Event()
    ready.set()
    active: dict = {}
    server = green530._server(app, ready, None, active)
    monkeypatch.setattr(green530, "DRAIN_SECONDS", 0.01)
    monkeypatch.setattr(green530, "FINALIZER_SECONDS", 0.02)

    class FailedStop(Exception):
        pass

    def fail(phase: str) -> None:
        raise FailedStop(phase)

    monkeypatch.setattr(green530, "_failed_stop", fail)
    task = asyncio.create_task(server.config.app({"type": "http"}, AsyncMock(), AsyncMock()))
    try:
        assert await asyncio.to_thread(entered.wait, 2)
        task.cancel()
        with pytest.raises(FailedStop, match="request finalizers"):
            await green530._drain(active)
        assert active and not finished.is_set()
        release.set()
        await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 2)
        assert finished.is_set()
        assert not active
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)
        pool.shutdown(wait=True)
