"""Explicit green-only API launcher; one process, two independent ASGI apps."""

from __future__ import annotations

import argparse
import asyncio
import ipaddress
import os
import signal
import socket
import ssl
import stat
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path

from fastapi import FastAPI
from starlette.responses import Response
from starlette.types import ASGIApp, Receive, Scope, Send
from uvicorn import Config, Server

from app.api.v1.endpoints import atlas_tools
from app.core.config import settings
from app.core.tenant import TenantMiddleware
from app.main import BROKER_PREFIX, RequestTelemetryMiddleware, create_web_app

WEB_PORT = 8080
BROKER_PORT = 18443
TLS_CERT = Path("/run/aethos-green530/broker.crt")
TLS_KEY = Path("/run/aethos-green530/broker.key")
PRIVATE_NETWORKS = tuple(
    map(ipaddress.IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
)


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


def _server(app: ASGIApp, ready: asyncio.Event, tls: ssl.SSLContext | None) -> Server:
    async def gated(scope: Scope, receive: Receive, send: Send) -> None:
        if not ready.is_set():
            await Response(status_code=503)(scope, receive, send)
            return
        await app(scope, receive, send)

    config = Config(
        gated,
        interface="asgi3",
        lifespan="off",
        http="h11",
        ws="none",
        proxy_headers=False,
        access_log=False,
        timeout_graceful_shutdown=10,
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


async def serve(broker_ip: str) -> None:
    broker_ip = private_ipv4(broker_ip)
    if not settings.aethos_hermes_tool_token.strip():
        raise RuntimeError("green broker bearer is required")
    tls = broker_tls_context(TLS_CERT, TLS_KEY)
    web = create_web_app()
    broker = create_broker_app()
    ready = asyncio.Event()
    stop = asyncio.Event()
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
        web_server, broker_server = servers = (
            _server(web, ready, None),
            _server(broker, ready, tls),
        )
        # Single existing application lifespan/queue connector; the broker
        # must not run worker, migration or duplicate startup/teardown hooks.
        async with web.router.lifespan_context(web):
            if stop.is_set():
                return
            workers = [
                asyncio.create_task(server.serve(sockets=[sock]))
                for server, sock in zip(servers, sockets, strict=True)
            ]
            stopper = asyncio.create_task(stop.wait())
            try:
                async with asyncio.timeout(10):
                    while not stop.is_set() and not any(worker.done() for worker in workers):
                        if web_server.started and broker_server.started:
                            ready.set()
                            break
                        await asyncio.sleep(0.01)
                finished, _ = await asyncio.wait(
                    [*workers, stopper], return_when=asyncio.FIRST_COMPLETED
                )
                if any(worker in finished for worker in workers):
                    for worker in workers:
                        if worker in finished:
                            worker.result()
                    raise RuntimeError("green API listener exited without a stop request")
            finally:
                request_stop()
                stopper.cancel()
                for server in servers:
                    server.should_exit = True
                await asyncio.gather(*workers, return_exceptions=True)
                await asyncio.gather(stopper, return_exceptions=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--broker-ip", required=True, type=private_ipv4)
    args = parser.parse_args()
    asyncio.run(serve(args.broker_ip))


if __name__ == "__main__":
    main()
