"""Paired lifecycle ordering with disposable HTTP/TLS clients and synthetic work."""

import asyncio
import signal
import socket
import sys
import time
from collections.abc import AsyncIterator
from contextlib import ExitStack, asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from starlette.types import Message

from app import green530, main
from app.core.stream_lifecycle import (
    OwnedStreamingResponse,
    PairedRequest,
    closing_stream,
    paired_request,
)
from app.core.tenant import TenantMiddleware
from app.services.hermes_client import HermesClient
from app.workers import procrastinate_app
from tests.unit.test_green530_mcp_callback import cert_pair
from tests.unit.test_green530_transport import EXECUTE, client_tls, wait_http


@pytest_asyncio.fixture
async def pair(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    pem, _, _ = cert_pair(tmp_path, "synthetic-lifecycle", ip="127.0.0.1")
    pem.with_suffix(".key").chmod(0o400)
    monkeypatch.setattr(green530, "TLS_CERT", pem)
    monkeypatch.setattr(green530, "TLS_KEY", pem.with_suffix(".key"))
    monkeypatch.setattr(green530.settings, "aethos_hermes_tool_token", "synthetic-token")
    sockets: list[socket.socket] = []
    urls: list[str] = []
    handlers: dict[int, Any] = {}
    bind = green530._bind

    def local_bind(stack: ExitStack, ip: str, port: int) -> socket.socket:
        sock = bind(stack, "127.0.0.1", 0)
        sockets.append(sock)
        urls.append(f"{'http' if port == 8080 else 'https'}://127.0.0.1:{sock.getsockname()[1]}")
        return sock

    loop = asyncio.get_running_loop()
    monkeypatch.setattr(loop, "add_signal_handler", lambda sig, cb: handlers.update({sig: cb}))
    monkeypatch.setattr(loop, "remove_signal_handler", lambda sig: handlers.pop(sig))
    monkeypatch.setattr(green530, "_bind", local_bind)
    return pem, sockets, urls, handlers


@pytest.mark.parametrize("trigger", ["signal", "deadline"])
async def test_interrupt_lifespan_entry(pair: Any, monkeypatch: pytest.MonkeyPatch, trigger: str) -> None:
    _, sockets, _, handlers = pair
    entered = asyncio.Event()
    rolled_back = asyncio.Event()

    async def open_queue() -> None:
        entered.set()
        await asyncio.Future()

    async def close_queue() -> None:
        await asyncio.sleep(0)
        rolled_back.set()

    queue = Mock(open_async=AsyncMock(side_effect=open_queue), close_async=AsyncMock(side_effect=close_queue))
    monkeypatch.setattr(procrastinate_app, "app", queue)
    monkeypatch.setattr(main.settings, "database_url", "postgresql://queue.invalid/synthetic")
    monkeypatch.setattr(green530, "create_web_app", lambda: FastAPI(lifespan=main.lifespan))
    monkeypatch.setattr(green530, "STARTUP_SECONDS", 0.05, raising=False)
    async with asyncio.timeout(2):
        task = asyncio.create_task(green530.serve("10.1.2.3"))
        try:
            await entered.wait()
            assert all(not s.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN) for s in sockets)
            if trigger == "signal":
                handlers[signal.SIGTERM]()
                assert await asyncio.wait_for(asyncio.shield(task), 0.5) is green530.StopOutcome.STOPPED_BEFORE_READY
            else:
                with pytest.raises(TimeoutError, match="startup"):
                    await asyncio.wait_for(asyncio.shield(task), 0.5)
            assert rolled_back.is_set()
            queue.close_async.assert_awaited_once()
            assert all(s.fileno() == -1 for s in sockets)
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)


@pytest.mark.parametrize("trigger", ["signal", "web", "broker", "deadline"])
async def test_pair_joins_active_requests_before_one_teardown(
    pair: Any, monkeypatch: pytest.MonkeyPatch, trigger: str
) -> None:
    pem, sockets, urls, handlers = pair
    fail = asyncio.Event()
    release = asyncio.Event()
    entered = {name: asyncio.Event() for name in ("web", "broker")}
    finalizing = {name: asyncio.Event() for name in entered}
    events: list[str] = []
    gates: list[asyncio.Event] = []
    gate_at_worker_exit: asyncio.Future[bool] = asyncio.get_running_loop().create_future()

    class FailedStop(Exception):
        pass

    def abort(phase: str) -> None:
        raise FailedStop(phase)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        events.append("open")
        yield
        events.append("teardown")

    @asynccontextmanager
    async def request(name: str) -> AsyncIterator[None]:
        entered[name].set()
        try:
            yield
        finally:
            finalizing[name].set()
            await release.wait()
            assert "teardown" not in events
            events.append(name)

    web, broker = FastAPI(lifespan=lifespan), FastAPI()
    for app in (web, broker):
        app.add_middleware(TenantMiddleware)
        app.add_middleware(green530.RequestTelemetryMiddleware)

    @web.get("/health")
    async def health() -> dict[str, bool]:
        return {"ok": True}

    @web.get("/stream")
    async def stream() -> StreamingResponse:
        async def body() -> AsyncIterator[str]:
            async with request("web"):
                yield "data: start\n\n"
                await asyncio.Future()

        return OwnedStreamingResponse(body(), media_type="text/event-stream")

    @broker.post(EXECUTE)
    async def execute() -> None:
        async with request("broker"):
            await asyncio.Future()

    build_server = green530._server

    def server(
        app: Any, ready: asyncio.Event, tls: Any, active: dict[asyncio.Task[None], PairedRequest]
    ) -> Any:
        gates.append(ready)
        instance = build_server(app, ready, tls, active)
        if trigger == ("broker" if tls else "web"):
            async def fail_loop() -> None:
                await fail.wait()
                # This callback is queued before the supervisor's wait wakes.
                asyncio.get_running_loop().call_soon(
                    lambda: gate_at_worker_exit.set_result(ready.is_set())
                )
                raise RuntimeError("synthetic listener failure")

            instance.main_loop = fail_loop

        return instance

    monkeypatch.setattr(green530, "create_web_app", lambda: web)
    monkeypatch.setattr(green530, "create_broker_app", lambda: broker)
    monkeypatch.setattr(green530, "_server", server)
    monkeypatch.setattr(green530, "DRAIN_SECONDS", 0.05, raising=False)
    monkeypatch.setattr(green530, "FINALIZER_SECONDS", 0.2 if trigger == "deadline" else 1, raising=False)
    monkeypatch.setattr(green530, "_failed_stop", abort, raising=False)
    async with asyncio.timeout(5), httpx.AsyncClient(trust_env=False, verify=client_tls(pem)) as client:
        task = asyncio.create_task(green530.serve("10.1.2.3"))
        call = None
        try:
            await asyncio.sleep(0)
            ordinary, callback = urls
            await wait_http(client, ordinary + "/health")
            async with client.stream("GET", ordinary + "/stream") as response:
                lines = response.aiter_lines()
                assert await anext(lines) == "data: start"
                call = asyncio.create_task(client.post(callback + EXECUTE))
                await entered["broker"].wait()
                if trigger in ("signal", "deadline"):
                    handlers[signal.SIGTERM]()
                else:
                    fail.set()
                    assert not await gate_at_worker_exit
                await asyncio.gather(*(event.wait() for event in finalizing.values()))
                assert all(not gate.is_set() for gate in gates)
                assert all(sock.fileno() == -1 for sock in sockets)
                assert events == ["open"]
                if trigger == "deadline":
                    with pytest.raises(FailedStop, match="request finalizers"):
                        await asyncio.wait_for(asyncio.shield(task), 0.8)
                    assert events == ["open"]
                else:
                    release.set()
                    if trigger == "signal":
                        await task
                    else:
                        with pytest.raises(RuntimeError, match="synthetic listener failure"):
                            await task
                    assert events[0] == "open" and events[-1] == "teardown"
                    assert sorted(events[1:-1]) == ["broker", "web"]
        finally:
            release.set()
            if call is not None:
                call.cancel()
                await asyncio.gather(call, return_exceptions=True)
            if not task.done() and handlers:
                handlers[signal.SIGTERM]()
            await asyncio.gather(task, return_exceptions=True)
            # Only the injected abort returns control to this loop.
            synthetic = [t for t in asyncio.all_tasks() if t.get_name() == "green530 lifespan"]
            for pending in synthetic:
                pending.cancel()
            await asyncio.gather(*synthetic, return_exceptions=True)


async def test_sse_closes_nested_iterator_suspended_at_send() -> None:
    sending = asyncio.Event()
    close_started = asyncio.Event()
    release = asyncio.Event()

    async def upstream() -> AsyncIterator[str]:
        try:
            yield "data: start\n\n"
        finally:
            close_started.set()
            await release.wait()

    async def body() -> AsyncIterator[str]:
        async with closing_stream(upstream()) as stream:
            async for frame in stream:
                yield frame

    async def send(message: Message) -> None:
        if message["type"] == "http.response.body":
            sending.set()
            await asyncio.Future()

    async def receive() -> Message:
        return await asyncio.Future()

    token = paired_request.set(PairedRequest())
    try:
        task = asyncio.create_task(OwnedStreamingResponse(body())({"type": "http"}, receive, send))
        try:
            async with asyncio.timeout(2):
                await sending.wait()
                task.cancel()
                await close_started.wait()
                assert not task.done()
        finally:
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await task
    finally:
        paired_request.reset(token)


async def test_sse_cancel_during_actual_hermes_response_exit(monkeypatch: pytest.MonkeyPatch) -> None:
    entering_exit = asyncio.Event()
    release_exit = asyncio.Event()
    exited = asyncio.Event()

    async def lines() -> AsyncIterator[str]:
        yield 'data: {"type":"response.output_text.delta","delta":"Synthetic text"}'

    @asynccontextmanager
    async def stream(*args: Any, **kwargs: Any) -> AsyncIterator[Any]:
        try:
            yield SimpleNamespace(raise_for_status=lambda: None, aiter_lines=lines)
        finally:
            entering_exit.set()
            await release_exit.wait()
            exited.set()

    @asynccontextmanager
    async def client() -> AsyncIterator[Any]:
        yield SimpleNamespace(stream=stream)

    monkeypatch.setattr(HermesClient, "_new_client", lambda self: client())
    hermes = HermesClient(base_url="http://fixture.invalid", api_key="synthetic")

    async def send(message: Message) -> None:
        pass

    async def receive() -> Message:
        return await asyncio.Future()

    token = paired_request.set(PairedRequest())
    try:
        response = OwnedStreamingResponse(hermes.stream_response(
            input_text="fixture", conversation="fixture", instructions="fixture",
        ))
        task = asyncio.create_task(response({"type": "http"}, receive, send))
        try:
            async with asyncio.timeout(2):
                await entering_exit.wait()
                task.cancel()
                # Give cancellation a deterministic turn before releasing cleanup.
                await asyncio.sleep(0)
                await asyncio.sleep(0)
        finally:
            release_exit.set()
            with pytest.raises(asyncio.CancelledError):
                await task
        assert exited.is_set()
    finally:
        paired_request.reset(token)


@pytest.mark.parametrize("trigger", ["disconnect", "paired_stop"])
async def test_sse_awaited_hermes_cleanup_survives_shutdown_trigger(
    monkeypatch: pytest.MonkeyPatch, trigger: str,
) -> None:
    entering_exit, release_exit, exited, disconnected = (asyncio.Event() for _ in range(4))

    async def lines() -> AsyncIterator[str]:
        yield 'data: {"type":"response.output_text.delta","delta":"Synthetic text"}'

    @asynccontextmanager
    async def stream(*args: Any, **kwargs: Any) -> AsyncIterator[Any]:
        try:
            yield SimpleNamespace(raise_for_status=lambda: None, aiter_lines=lines)
        finally:
            entering_exit.set()
            await release_exit.wait()
            exited.set()

    @asynccontextmanager
    async def client() -> AsyncIterator[Any]:
        yield SimpleNamespace(stream=stream)

    monkeypatch.setattr(HermesClient, "_new_client", lambda self: client())
    hermes = HermesClient(base_url="http://fixture.invalid", api_key="synthetic")

    async def receive() -> Message:
        await disconnected.wait()
        return {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        pass

    request = PairedRequest()
    token = paired_request.set(request)
    try:
        response = OwnedStreamingResponse(hermes.stream_response(
            input_text="fixture", conversation="fixture", instructions="fixture",
        ))
        task = asyncio.create_task(response({"type": "http"}, receive, send))
        try:
            async with asyncio.timeout(2):
                await entering_exit.wait()
                if trigger == "disconnect":
                    disconnected.set()
                else:
                    request.cancel()
                await asyncio.sleep(0)
                assert not task.done() and not exited.is_set()
        finally:
            release_exit.set()
            await asyncio.wait_for(task, 2)
        assert exited.is_set()
    finally:
        paired_request.reset(token)


async def test_paired_drain_fails_without_teardown_when_hermes_exit_remains_blocked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entered, release, finished = (asyncio.Event() for _ in range(3))

    async def lines() -> AsyncIterator[str]:
        yield 'data: {"type":"response.output_text.delta","delta":"Synthetic text"}'

    @asynccontextmanager
    async def stream(*args: Any, **kwargs: Any) -> AsyncIterator[Any]:
        try:
            yield SimpleNamespace(raise_for_status=lambda: None, aiter_lines=lines)
        finally:
            entered.set()
            await release.wait()
            finished.set()

    @asynccontextmanager
    async def client() -> AsyncIterator[Any]:
        yield SimpleNamespace(stream=stream)

    monkeypatch.setattr(HermesClient, "_new_client", lambda self: client())
    monkeypatch.setattr(green530, "DRAIN_SECONDS", 0.01)
    monkeypatch.setattr(green530, "FINALIZER_SECONDS", 0.01)

    class FailedStop(Exception):
        pass

    def fail(phase: str) -> None:
        raise FailedStop(phase)

    monkeypatch.setattr(green530, "_failed_stop", fail)

    async def receive() -> Message:
        return await asyncio.Future()

    async def send(message: Message) -> None:
        pass

    request = PairedRequest()
    token = paired_request.set(request)
    hermes = HermesClient(base_url="http://fixture.invalid", api_key="synthetic")
    task = asyncio.create_task(OwnedStreamingResponse(hermes.stream_response(
        input_text="fixture", conversation="fixture", instructions="fixture",
    ))({"type": "http"}, receive, send))
    try:
        async with asyncio.timeout(2):
            await entered.wait()
            with pytest.raises(FailedStop, match="request finalizers"):
                await green530._drain({task: request})
            assert not task.done() and not finished.is_set()
    finally:
        release.set()
        await asyncio.wait_for(task, 2)
        paired_request.reset(token)
    assert finished.is_set()


async def test_watchdog_exits_nonzero_without_unwinding() -> None:
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "tests.unit.test_green530_lifecycle", stdout=asyncio.subprocess.PIPE
    )
    try:
        stdout, _ = await asyncio.wait_for(process.communicate(), 20)
        assert process.returncode == 70
        assert stdout == b"watchdog armed\n"
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()


if __name__ == "__main__":
    try:
        with green530._watchdog(0.1, "synthetic blocking phase"):
            print("watchdog armed", flush=True)
            time.sleep(3)
    finally:
        print("unexpected cleanup", flush=True)
