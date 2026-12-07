"""Explicit green-only API launcher; one process, two independent ASGI apps."""

from __future__ import annotations

import argparse
import asyncio
import ipaddress
import logging
import os
import signal
import socket
import ssl
import stat
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from enum import Enum, auto
from pathlib import Path
from threading import Timer
from typing import NoReturn

from fastapi import FastAPI
from starlette.middleware import Middleware
from starlette.responses import Response
from starlette.types import ASGIApp, Receive, Scope, Send
from uvicorn import Config, Server

from app.api.v1.endpoints import atlas_tools
from app.core.config import settings
from app.core.stream_lifecycle import (
    PairedRequest,
    PairedRequestBoundary,
    PairedThreadPool,
    paired_request,
)
from app.core.tenant import TenantMiddleware
from app.main import BROKER_PREFIX, RequestTelemetryMiddleware, create_web_app

WEB_PORT = 8080
BROKER_PORT = 18443
STARTUP_SECONDS = 10
DRAIN_SECONDS = 10
FINALIZER_SECONDS = 5
TEARDOWN_SECONDS = 10
WORKER_STOP_SECONDS = 1
EXIT_SECONDS = 3
TLS_CERT = Path("/run/aethos-green530/broker.crt")
TLS_KEY = Path("/run/aethos-green530/broker.key")
PRIVATE_NETWORKS = tuple(
    map(ipaddress.IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
)
logger = logging.getLogger(__name__)


class StopOutcome(Enum):
    CLEAN = auto()
    STOPPED_BEFORE_READY = auto()
    DRAIN_GRACE_EXPIRED = auto()


def create_broker_app() -> FastAPI:
    broker = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)
    broker.add_middleware(TenantMiddleware)
    broker.add_middleware(RequestTelemetryMiddleware)
    broker.include_router(atlas_tools.router, prefix=BROKER_PREFIX)
    return broker


def private_ipv4(value: str) -> str:
    try:
        ip = ipaddress.IPv4Address(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("broker requires a numeric RFC1918 IPv4 address") from exc
    if not any(ip in network for network in PRIVATE_NETWORKS):
        raise argparse.ArgumentTypeError("broker requires a numeric RFC1918 IPv4 address")
    return str(ip)


def broker_tls_context(cert: Path, key: Path) -> ssl.SSLContext:
    """Load a non-symlink, owner-only key. Mount ownership is attested separately."""
    fd = os.open(key, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) != 0o400
        ):
            raise ValueError("broker key must be a regular API-owned 0400 file")
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(cert, f"/proc/self/fd/{fd}", password=b"")
        return ctx
    finally:
        os.close(fd)


class _ControlledServer(Server):
    @contextmanager
    def capture_signals(self) -> Iterator[None]:
        # The paired launcher, not each Uvicorn server, handles process signals.
        yield

    async def shutdown(self, sockets: list[socket.socket] | None = None) -> None:
        # Uvicorn 0.47 cancels but does not join timed-out request tasks. Only
        # the supervisor may close/drain either listener, even on failure.
        pass

    def close_listeners(self) -> None:
        for listener in getattr(self, "servers", ()):
            listener.close()

    def close_idle_connections(self) -> None:
        for connection in tuple(self.server_state.connections):
            connection.shutdown()


def _server(
    app: ASGIApp,
    ready: asyncio.Event,
    tls: ssl.SSLContext | None,
    active: dict[asyncio.Task[None], PairedRequest],
) -> _ControlledServer:
    async def gated(scope: Scope, receive: Receive, send: Send) -> None:
        if not ready.is_set():
            await Response(status_code=503)(scope, receive, send)
            return
        task = asyncio.current_task()
        assert task is not None
        request = active[task] = PairedRequest()
        token = paired_request.set(request)
        try:
            await app(scope, receive, send)
        finally:
            try:
                await request.join_offloads()
            finally:
                paired_request.reset(token)
                del active[task]

    config = Config(
        gated,
        interface="asgi3",
        lifespan="off",
        http="h11",
        ws="none",
        proxy_headers=False,
        access_log=False,
        limit_concurrency=64 if tls is not None else None,
    )
    config.load()
    config.ssl = tls  # Uvicorn passes this context to loop.create_server.
    return _ControlledServer(config)


def _bind(stack: ExitStack, ip: str, port: int) -> socket.socket:
    sock = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((ip, port))
    return sock


def _failed_stop(_phase: str) -> NoReturn:
    # A second cancellation (including asyncio.run's blanket cancellation)
    # could interrupt ongoing finalizers. Fail the process without triggering
    # lifespan/atexit cleanup while resource ownership is still outstanding.
    # Exit before attempting potentially blocking logs or telemetry flushes.
    os._exit(70)


@contextmanager
def _watchdog(seconds: float, phase: str) -> Iterator[None]:
    # Backstop for blocking synchronous calls (notably telemetry flush). The
    # operator stop budget still must cover a wedged interpreter/native code.
    timer = Timer(seconds, _failed_stop, (phase,))
    timer.daemon = True
    timer.start()
    try:
        yield
    finally:
        timer.cancel()


async def _drain(active: dict[asyncio.Task[None], PairedRequest]) -> bool:
    # Admission is closed before this snapshot; no later ASGI task can use
    # shared resources. Wait on the full request task, not the server loop.
    if not active:
        return False
    _, pending = await asyncio.wait(tuple(active), timeout=DRAIN_SECONDS)
    if not pending:
        return False
    logger.warning("green530 drain grace expired; stopping streams and joining admitted work")
    for task in pending:
        if request := active.get(task):
            request.cancel()
    _, pending = await asyncio.wait(pending, timeout=FINALIZER_SECONDS)
    if pending:
        _failed_stop("request finalizers")
    return True


async def serve(broker_ip: str) -> StopOutcome:
    broker_ip = private_ipv4(broker_ip)
    if not settings.aethos_hermes_tool_token.strip():
        raise RuntimeError("green broker bearer is required")
    tls = broker_tls_context(TLS_CERT, TLS_KEY)
    web = create_web_app()
    web.state.green530_paired = True
    broker = create_broker_app()
    for app in (web, broker):
        app.user_middleware.append(Middleware(PairedRequestBoundary))
    ready = asyncio.Event()
    stop = asyncio.Event()
    active: dict[asyncio.Task[None], PairedRequest] = {}
    loop = asyncio.get_running_loop()

    def request_stop() -> None:
        ready.clear()
        stop.set()

    with ExitStack() as stack:
        for signum in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(signum, request_stop)
            stack.callback(loop.remove_signal_handler, signum)
        # Bind both exact tuples before either socket accepts requests. No
        # wildcard/port fallback if the callback address is absent or occupied.
        sockets = (_bind(stack, "0.0.0.0", WEB_PORT), _bind(stack, broker_ip, BROKER_PORT))
        servers = (
            _server(web, ready, None, active),
            _server(broker, ready, tls, active),
        )
        started = asyncio.Event()
        teardown = asyncio.Event()

        async def shared_lifespan() -> None:
            # Enter and exit in the same task/context. Do not cancel this task
            # after entry: only the successful drain may release teardown.
            async with web.router.lifespan_context(web):
                started.set()
                await teardown.wait()

        async def run_listener(server: _ControlledServer, sock: socket.socket) -> None:
            try:
                await server.serve(sockets=[sock])
            finally:
                # Before task completion, not when the supervisor wakes up.
                ready.clear()

        async def start_pair() -> None:
            await started.wait()
            workers.extend(
                asyncio.create_task(run_listener(server, sock))
                for server, sock in zip(servers, sockets, strict=True)
            )
            while not all(server.started for server in servers):
                check_workers()
                await asyncio.sleep(0.01)
            check_workers()

        def check_workers() -> None:
            for worker in workers:
                if worker.done():
                    worker.result()
                    raise RuntimeError("green API listener exited without a stop request")

        workers: list[asyncio.Task[None]] = []
        deadline = loop.time() + STARTUP_SECONDS
        lifespan = asyncio.create_task(shared_lifespan(), name="green530 lifespan")
        boot = asyncio.create_task(start_pair())
        stopper = asyncio.create_task(stop.wait())
        try:
            with _watchdog(STARTUP_SECONDS + TEARDOWN_SECONDS + WORKER_STOP_SECONDS, "startup"):
                finished, _ = await asyncio.wait(
                    (lifespan, boot, stopper),
                    timeout=max(0, deadline - loop.time()),
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if lifespan in finished:
                    lifespan.result()
                    raise RuntimeError("green API lifespan exited during startup")
                if stop.is_set():
                    logger.warning("green530 stopped before paired readiness")
                    return StopOutcome.STOPPED_BEFORE_READY
                if boot not in finished:
                    raise TimeoutError("green API startup timed out")
                boot.result()
                check_workers()
                if loop.time() >= deadline:
                    raise TimeoutError("green API startup timed out before readiness commit")
                ready.set()
            finished, _ = await asyncio.wait(
                (*workers, stopper), return_when=asyncio.FIRST_COMPLETED
            )
            if any(worker in finished or worker.done() for worker in workers):
                check_workers()
        finally:
            request_stop()
            with _watchdog(
                WORKER_STOP_SECONDS + DRAIN_SECONDS + FINALIZER_SECONDS + TEARDOWN_SECONDS + 1,
                "paired shutdown",
            ):
                boot.cancel()
                stopper.cancel()
                await asyncio.gather(boot, stopper, return_exceptions=True)
                for server, worker in zip(servers, workers, strict=False):
                    server.should_exit = True
                    if not server.started and not worker.done():
                        worker.cancel()
                for server in servers:
                    server.close_listeners()
                for sock in sockets:
                    sock.close()
                for server in servers:
                    server.close_idle_connections()
                if workers:
                    _, pending = await asyncio.wait(workers, timeout=WORKER_STOP_SECONDS)
                    if pending:
                        _failed_stop("listener loops")
                forced = await _drain(active)
                if started.is_set():
                    teardown.set()
                elif not lifespan.done():
                    lifespan.cancel()
                _, pending = await asyncio.wait((lifespan,), timeout=TEARDOWN_SECONDS)
                if pending:
                    _failed_stop("lifespan rollback or teardown")
                if not lifespan.cancelled():
                    lifespan.result()
                # Also retrieve secondary worker exceptions on paired failure.
                await asyncio.gather(*workers, return_exceptions=True)
        return StopOutcome.DRAIN_GRACE_EXPIRED if forced else StopOutcome.CLEAN


def _paired_loop() -> asyncio.AbstractEventLoop:
    loop = asyncio.new_event_loop()
    loop.set_default_executor(PairedThreadPool(thread_name_prefix="green530"))
    return loop


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--broker-ip", required=True, type=private_ipv4)
    args = parser.parse_args()

    async def run() -> StopOutcome:
        try:
            return await serve(args.broker_ip)
        finally:
            # Remain armed through Runner cleanup and interpreter exit.
            exit_timer = Timer(EXIT_SECONDS, _failed_stop, ("process exit",))
            exit_timer.daemon = True
            exit_timer.start()

    outcome = asyncio.run(run(), loop_factory=_paired_loop)
    if outcome is not StopOutcome.CLEAN:
        logger.warning("green530 process outcome: %s", outcome.name)
        raise SystemExit(75)


if __name__ == "__main__":
    main()
