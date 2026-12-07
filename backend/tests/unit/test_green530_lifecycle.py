"""Paired lifecycle ordering with disposable HTTP/TLS clients and synthetic work."""

import asyncio
import signal
import socket
from collections.abc import AsyncIterator
from contextlib import ExitStack, asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from fastapi.responses import StreamingResponse

from app import green530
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

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        try:
            entered.set()
            await asyncio.Future()
            pytest.fail("pending startup never became ready")
            yield
        finally:
            await asyncio.sleep(0)
            rolled_back.set()

    monkeypatch.setattr(green530, "create_web_app", lambda: FastAPI(lifespan=lifespan))
    monkeypatch.setattr(green530, "STARTUP_SECONDS", 0.05, raising=False)
    async with asyncio.timeout(2):
        task = asyncio.create_task(green530.serve("10.1.2.3"))
        try:
            await entered.wait()
            assert all(not s.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN) for s in sockets)
            if trigger == "signal":
                handlers[signal.SIGTERM]()
                await asyncio.wait_for(asyncio.shield(task), 0.5)
            else:
                with pytest.raises(TimeoutError, match="startup"):
                    await asyncio.wait_for(asyncio.shield(task), 0.5)
            assert rolled_back.is_set()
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

    @web.get("/health")
    async def health() -> dict[str, bool]:
        return {"ok": True}

    @web.get("/stream")
    async def stream() -> StreamingResponse:
        async def body() -> AsyncIterator[str]:
            async with request("web"):
                yield "data: start\n\n"
                await asyncio.Future()

        return StreamingResponse(body(), media_type="text/event-stream")

    @broker.post(EXECUTE)
    async def execute() -> None:
        async with request("broker"):
            await asyncio.Future()

    build_server = green530._server

    def server(app: Any, ready: asyncio.Event, tls: Any) -> Any:
        gates.append(ready)
        instance = build_server(app, ready, tls)
        if trigger == ("broker" if tls else "web"):
            async def fail_loop() -> None:
                await fail.wait()
                raise RuntimeError("synthetic listener failure")

            instance.main_loop = fail_loop
        # Make the pre-fix Uvicorn cancellation reachable in this fixture too.
        instance.config.timeout_graceful_shutdown = 0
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
                assert await anext(response.aiter_lines()) == "data: start"
                call = asyncio.create_task(client.post(callback + EXECUTE))
                await entered["broker"].wait()
                if trigger in ("signal", "deadline"):
                    handlers[signal.SIGTERM]()
                else:
                    fail.set()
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
