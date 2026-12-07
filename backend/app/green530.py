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
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from contextvars import copy_context
from enum import Enum, auto
from pathlib import Path
from threading import Event, Thread, Timer
from typing import NoReturn

from fastapi import FastAPI
from starlette.middleware import Middleware
from starlette.responses import Response
from starlette.types import ASGIApp, Receive, Scope, Send
from uvicorn import Config, Server

from app.api.v1.endpoints import atlas_tools
from app.core.config import settings
from app.core.paired_stop import PairedStop, paired_stop, stop_phase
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


def _hard_reporter() -> Callable[[bytes], None]:
    """Start before interpreter shutdown forbids creating new threads."""
    ready = Event()
    settled = Event()
    payload = b""

    def write() -> None:
        ready.wait()
        try:
            os.write(2, payload)
        except OSError:
            pass
        finally:
            settled.set()

    Thread(target=write, daemon=True, name="green530 hard reporter").start()

    def report(line: bytes) -> None:
        nonlocal payload
        payload = line
        ready.set()
        settled.wait(0.02)

    return report


def _failed_stop(phase: str) -> NoReturn:
    # Don't unwind live ownership or risk blocking on logging or stderr.
    state = paired_stop.get()
    primary = type(state.primary).__name__ if state and state.primary is not None else "none"
    line = (
        f"green530 hard stop: boundary={phase}; phase={state.phase if state else phase}; "
        f"trigger={state.trigger if state else 'none'}; primary_type={primary}; "
        f"interrupts={','.join(state.interrupts) if state else ''}; "
        f"failure_phase={state.failure_phase if state else 'none'}\n"
    ).encode()
    try:
        report = state.report_hard_failure if state else None
        (report or _hard_reporter())(line)
    finally:
        os._exit(70)


@contextmanager
def _watchdog(seconds: float, phase: str) -> Iterator[None]:
    # Backstop for blocking synchronous calls (notably telemetry flush). The
    # operator stop budget still must cover a wedged interpreter/native code.
    timer = Timer(seconds, copy_context().run, (_failed_stop, phase))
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
    stop_phase("request drain")
    _, pending = await asyncio.wait(tuple(active), timeout=DRAIN_SECONDS)
    if not pending:
        return False
    stop_phase("request finalizers")
    for task in pending:
        if request := active.get(task):
            request.cancel()
    _, pending = await asyncio.wait(pending, timeout=FINALIZER_SECONDS)
    if pending:
        _failed_stop("request finalizers")
    return True


async def serve(broker_ip: str) -> StopOutcome:
    state = paired_stop.get() or PairedStop()
    token = paired_stop.set(state)
    try:
        return await _serve(broker_ip, state)
    finally:
        paired_stop.reset(token)


async def _serve(broker_ip: str, state: PairedStop) -> StopOutcome:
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

    def fence() -> None:
        ready.clear()
        stop.set()

    def request_stop(signum: signal.Signals) -> None:
        state.interrupt(signum.name)
        fence()

    with ExitStack() as stack:
        for signum in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(signum, lambda sig=signum: request_stop(sig))
            stack.callback(loop.remove_signal_handler, signum)
        deadline = loop.time() + STARTUP_SECONDS
        # Keep the original clock armed through any pre-ready rollback.
        startup_guard = stack.enter_context(ExitStack())
        startup_guard.enter_context(_watchdog(
            STARTUP_SECONDS + WORKER_STOP_SECONDS + TEARDOWN_SECONDS + 1,
            "startup and rollback",
        ))
        stop_phase("listener setup")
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

        async def run_listener(name: str, server: _ControlledServer, sock: socket.socket) -> None:
            try:
                await server.serve(sockets=[sock])
            finally:
                # Before task completion, not when the supervisor wakes up.
                if not stop.is_set():
                    state.note_trigger(f"{name} listener exit")
                ready.clear()

        async def start_pair() -> None:
            await started.wait()
            stop_phase("listener startup")
            workers.extend(
                asyncio.create_task(run_listener(name, server, sock))
                for name, server, sock in zip(("web", "broker"), servers, sockets, strict=True)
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
        stop_phase("lifespan startup")
        lifespan = asyncio.create_task(shared_lifespan(), name="green530 lifespan")
        boot = asyncio.create_task(start_pair())
        stopper = asyncio.create_task(stop.wait())
        primary: BaseException | None = None
        pre_ready = False
        teardown_error: Exception | None = None
        try:
            finished, _ = await asyncio.wait(
                (lifespan, boot, stopper),
                timeout=max(0, deadline - loop.time()),
                return_when=asyncio.FIRST_COMPLETED,
            )
            if lifespan in finished:
                lifespan.result()
                raise RuntimeError("green API lifespan exited during startup")
            if stop.is_set():
                check_workers()
                pre_ready = True
            else:
                if boot not in finished:
                    state.interrupt("startup deadline")
                    raise TimeoutError("green API startup timed out")
                boot.result()
                check_workers()
                if loop.time() >= deadline:
                    state.interrupt("startup deadline")
                    raise TimeoutError("green API startup timed out before readiness commit")
                ready.set()
                stop_phase("serving")
                startup_guard.close()
            if not pre_ready:
                finished, _ = await asyncio.wait(
                    (*workers, stopper), return_when=asyncio.FIRST_COMPLETED
                )
                if any(worker in finished or worker.done() for worker in workers):
                    check_workers()
        except BaseException as exc:
            primary = exc
            state.fail(exc)
            state.note_trigger(f"{state.phase} failure")
        finally:
            fence()
            with _watchdog(
                WORKER_STOP_SECONDS + DRAIN_SECONDS + FINALIZER_SECONDS + TEARDOWN_SECONDS + 1,
                "paired shutdown",
            ):
                if not state.rollback_started:
                    stop_phase("listener loops")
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
                    stop_phase("shared teardown")
                    teardown.set()
                elif not lifespan.done() and not state.rollback_started:
                    stop_phase("startup cancellation")
                    lifespan.cancel()
                _, pending = await asyncio.wait((lifespan,), timeout=TEARDOWN_SECONDS)
                if pending:
                    _failed_stop(state.phase)
                if not lifespan.cancelled():
                    try:
                        lifespan.result()
                    except Exception as exc:
                        teardown_error = exc
                # Also retrieve secondary worker exceptions on paired failure.
                await asyncio.gather(*workers, return_exceptions=True)
        if state.primary is not None and state.primary is not primary:
            # The queue failed before a subsequent deadline or signal.
            if primary is not None:
                state.primary.add_note(f"green530 secondary startup error: {type(primary).__name__}")
            primary = state.primary
        if primary is not None:
            primary.add_note(f"green530 trigger: {state.trigger}; interrupts={state.interrupts}")
            if teardown_error is not None and teardown_error is not primary:
                raise primary from teardown_error
            raise primary
        if teardown_error is not None:
            state.fail(teardown_error)
            teardown_error.add_note(f"green530 trigger: {state.trigger}")
            raise teardown_error
        if pre_ready:
            return StopOutcome.STOPPED_BEFORE_READY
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
            exit_timer = Timer(EXIT_SECONDS, copy_context().run, (_failed_stop, "process exit"))
            exit_timer.daemon = True
            exit_timer.start()

    state = PairedStop(report_hard_failure=_hard_reporter())
    token = paired_stop.set(state)
    try:
        outcome = asyncio.run(run(), loop_factory=_paired_loop)
    finally:
        paired_stop.reset(token)
    if outcome is not StopOutcome.CLEAN:
        logger.warning("green530 process outcome: %s", outcome.name)
        raise SystemExit(75)


if __name__ == "__main__":
    main()
