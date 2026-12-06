"""Real local sockets, synthetic keys and no DB, Docker or live services."""

from __future__ import annotations

import argparse
import asyncio
import os
import signal
import socket
import ssl
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest

from app import green530
from app.api.v1.endpoints import atlas_tools
from app.core.db import get_service_role_client
from app.core.rbac import UserRole
from app.services import atlas_context
from app.services.agent_run_ledger import AgentRunLedger
from app.services.agent_tool_policy import AgentToolPolicyDecision
from app.services.atlas_broker import AgentToolPolicy
from app.services.security_service import SecurityService
from tests.unit.test_green530_mcp_callback import cert_pair

EXECUTE = "/api/v1/atlas-tools/execute"
BEARER = {"Authorization": "Bearer fixture-tool-token"}


def client_tls(pem: Path) -> ssl.SSLContext:
    return ssl.create_default_context(cafile=str(pem))


async def wait_http(client: httpx.AsyncClient, url: str) -> None:
    async with asyncio.timeout(6):
        while True:
            try:
                if (await client.get(url)).status_code == 200:
                    return
            except httpx.TransportError:
                pass
            await asyncio.sleep(0.02)


async def test_paired_servers_tls_only_policy_and_restart_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pem, _, _ = cert_pair(tmp_path, "synthetic-approved", ip="127.0.0.2")
    other_pem, _, _ = cert_pair(tmp_path, "synthetic-replacement", ip="127.0.0.2")
    for leaf in (pem, other_pem):
        leaf.with_suffix(".key").chmod(0o400)

    web = green530.create_web_app()
    broker = green530.create_broker_app()
    broker.dependency_overrides[get_service_role_client] = object
    tool = "aethos.operational_health.read_pack"
    handler = AsyncMock(return_value={"fixture": "allowed"})

    monkeypatch.setitem(
        atlas_tools._TOOL_DISPATCH, tool, replace(atlas_tools._TOOL_DISPATCH[tool], handler=handler)
    )
    monkeypatch.setattr(AgentRunLedger, "start_run", AsyncMock(return_value=None))
    monkeypatch.setattr(AgentRunLedger, "record_tool_invocation", AsyncMock())
    monkeypatch.setattr(AgentRunLedger, "complete_run", AsyncMock())
    monkeypatch.setattr(green530.settings, "database_url", "")
    monkeypatch.setattr(green530.settings, "aethos_hermes_tool_token", "fixture-tool-token")
    monkeypatch.setattr(atlas_tools.settings, "aethos_hermes_tool_token", "fixture-tool-token")
    monkeypatch.setattr(
        atlas_context.settings, "atlas_context_signing_secret", "offline-green-context-secret"
    )
    monkeypatch.setattr(green530, "create_web_app", lambda: web)
    monkeypatch.setattr(green530, "create_broker_app", lambda: broker)
    monkeypatch.setattr(green530, "private_ipv4", lambda ip: ip)
    monkeypatch.setattr(
        SecurityService, "tenant_user_membership", AsyncMock(return_value={"role": "viewer"})
    )

    async def decide(policy: AgentToolPolicy, **kwargs: Any) -> AgentToolPolicyDecision:
        assert "operational_health.read" in kwargs["required_privileges"]
        allowed = policy.tenant_id == "fixture-green-tenant"
        return AgentToolPolicyDecision(
            allowed, allowed, False, "fixture", UserRole.admin, UserRole.admin, 2
        )

    monkeypatch.setattr(AgentToolPolicy, "decide", decide)

    def body(tenant: str) -> dict[str, str]:
        return {
            "tool_name": tool,
            "context_ref": atlas_context.create_atlas_context_ref(
                tenant_id=tenant,
                user_id="fixture-user",
                thread_id="fixture-turn",
            ),
        }

    good = body("fixture-green-tenant")
    wrong_tenant = body("fixture-other-tenant")
    urls: list[str] = []
    bind = green530._bind

    def fixture_bind(stack: ExitStack, ip: str, port: int) -> socket.socket:
        assert (ip, port) in {("0.0.0.0", 8080), ("127.0.0.2", 18443)}
        host = "127.0.0.1" if port == 8080 else ip
        sock = bind(stack, host, 0)
        urls.append(f"{'http' if port == 8080 else 'https'}://{host}:{sock.getsockname()[1]}")
        return sock

    monkeypatch.setattr(green530, "_bind", fixture_bind)
    handlers: dict[int, Any] = {}
    loop = asyncio.get_running_loop()
    monkeypatch.setattr(
        loop, "add_signal_handler", lambda sig, callback: handlers.update({sig: callback})
    )
    monkeypatch.setattr(loop, "remove_signal_handler", lambda sig: handlers.pop(sig, None))

    for first, leaf in ((True, pem), (False, other_pem)):
        monkeypatch.setattr(green530, "TLS_CERT", leaf)
        monkeypatch.setattr(green530, "TLS_KEY", leaf.with_suffix(".key"))
        urls.clear()
        task = asyncio.create_task(green530.serve("127.0.0.2"))
        try:
            async with httpx.AsyncClient(
                trust_env=False, verify=client_tls(pem), timeout=1
            ) as client:
                # Verification still uses the actual fixture IP SAN.
                await asyncio.sleep(0)
                assert len(urls) == 2, task.exception() if task.done() else urls
                ordinary, broker_url = urls
                await wait_http(client, ordinary + "/health")
                assert (
                    await client.post(ordinary + EXECUTE, json=good, headers=BEARER)
                ).status_code == 404
                if first:
                    with pytest.raises((httpx.NetworkError, httpx.RemoteProtocolError)):
                        await client.post(
                            broker_url.replace("https:", "http:") + EXECUTE,
                            json=good,
                            headers=BEARER,
                        )
                    assert (await client.post(broker_url + EXECUTE, json=good)).status_code == 401
                    assert (
                        await client.post(broker_url + EXECUTE, json=wrong_tenant, headers=BEARER)
                    ).status_code == 403
                    assert (
                        await client.post(broker_url + EXECUTE, json=good, headers=BEARER)
                    ).status_code == 403
                    handler.assert_not_awaited()
                    monkeypatch.setattr(
                        SecurityService,
                        "tenant_user_membership",
                        AsyncMock(return_value={"role": "admin"}),
                    )
                    assert (
                        await client.post(broker_url + EXECUTE, json=good, headers=BEARER)
                    ).json()["result"] == {"fixture": "allowed"}
                else:
                    with pytest.raises(httpx.ConnectError, match="CERTIFICATE_VERIFY_FAILED"):
                        await client.post(broker_url + EXECUTE, json=good, headers=BEARER)
                handler.assert_awaited_once()
        finally:
            if not task.done():
                handlers[signal.SIGTERM]()
            await asyncio.wait_for(task, timeout=5)


@pytest.mark.parametrize("address", ["0.0.0.0", "::", "127.0.0.1", "api", "8.8.8.8", "169.254.3.5"])
def test_broker_rejects_non_rfc1918_bind(address: str) -> None:

    with pytest.raises(argparse.ArgumentTypeError):
        green530.private_ipv4(address)


def test_key_requires_exact_mode_and_refuses_symlinks(tmp_path: Path) -> None:
    pem, _, _ = cert_pair(tmp_path, "synthetic-mode")
    key = pem.with_suffix(".key")
    key.chmod(0o440)
    with pytest.raises(ValueError, match="API-owned 0400"):
        green530.broker_tls_context(pem, key)
    key.chmod(0o400)
    link = tmp_path / "link.key"
    link.symlink_to(key)
    with pytest.raises(OSError):
        green530.broker_tls_context(pem, link)


async def test_missing_private_bind_closes_web_before_startup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pem, _, _ = cert_pair(tmp_path, "synthetic-bind")
    key = pem.with_suffix(".key")
    key.chmod(0o400)
    monkeypatch.setattr(green530, "TLS_CERT", pem)
    monkeypatch.setattr(green530, "TLS_KEY", key)
    monkeypatch.setattr(green530.settings, "aethos_hermes_tool_token", "fixture-tool-token")
    web_sockets: list[socket.socket] = []
    real_bind = green530._bind

    def fixture_bind(stack: ExitStack, ip: str, port: int) -> socket.socket:
        if port == 18443:
            assert ip == "10.254.1.2"
            raise OSError("synthetic bind unavailable")
        web_socket = real_bind(stack, "127.0.0.1", 0)
        web_sockets.append(web_socket)
        assert not web_socket.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)
        return web_socket

    monkeypatch.setattr(green530, "_bind", fixture_bind)
    with pytest.raises(OSError, match="synthetic bind unavailable"):
        await green530.serve("10.254.1.2")
    assert len(web_sockets) == 1 and web_sockets[0].fileno() == -1


@pytest.mark.skipif(
    not os.environ.get("GREEN530_TEST_NGINX"),
    reason="requires disposable nginx binary (CI supplies it)",
)
async def test_effective_green_nginx_denies_before_proxy(tmp_path: Path) -> None:
    hits: list[bytes] = []

    async def upstream(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            hits.append(await reader.readuntil(b"\r\n\r\n"))
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nX-Accel-Buffering: no\r\nConnection: close\r\n\r\n"
            )
            writer.write(b"data: first\n\n")
            await writer.drain()
            await asyncio.sleep(0.15)
            writer.write(b"data: second\n\n")
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    front = Path(__file__).resolve().parents[3] / "frontend"
    async with await asyncio.start_server(upstream, "127.0.0.1", 0) as upstream_server:
        upstream_port = upstream_server.sockets[0].getsockname()[1]
        for surface in ("erp", "timesheets"):
            with socket.socket() as candidate:
                candidate.bind(("127.0.0.1", 0))
                port = candidate.getsockname()[1]
            config = (
                (front / "nginx.conf")
                .read_text()
                .replace("listen 80;", f"listen 127.0.0.1:{port};")
            )
            config = config.replace("api:8080", f"127.0.0.1:{upstream_port}")
            config = config.replace(
                "/etc/nginx/aethos/*.conf", str(front / "nginx.green530-deny.conf")
            )
            config_path = tmp_path / f"{surface}.conf"
            scratch = "\n".join(
                f"{directive}_temp_path {tmp_path}/{directive};"
                for directive in ("client_body", "proxy", "fastcgi", "uwsgi", "scgi")
            )
            config_path.write_text(
                f"pid {tmp_path}/{surface}.pid;\nerror_log stderr;\nevents {{}}\n"
                f"http {{ access_log off;\n{scratch}\n{config}\n}}"
            )
            proc = await asyncio.create_subprocess_exec(
                os.environ["GREEN530_TEST_NGINX"],
                "-p",
                str(tmp_path),
                "-c",
                str(config_path),
                "-g",
                "daemon off; master_process off;",
            )
            try:
                async with httpx.AsyncClient(
                    base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=2
                ) as client:
                    await wait_http(client, "/health.txt")
                    hits.clear()
                    for path in (
                        EXECUTE,
                        "/api/v1/atlas-tools",
                        EXECUTE + "/asset.js",
                        "/api//v1/atlas-tools/execute",
                        "/api/v1/%61tlas-tools/execute",
                        "/api/v1%2Fatlas-tools%2Fexecute",
                        "/api/v1/%2561tlas-tools/execute",
                        "/api/v1%5Catlas-tools/execute",
                        "/alternate/api/v1/ATLAS-TOOLS/execute",
                    ):
                        result = await client.post(path, headers=BEARER)
                        assert result.status_code == 404, (surface, path, result.status_code)
                        assert "location" not in result.headers
                    assert hits == []
                    assert (await client.get("/health")).status_code == 200
                    async with client.stream(
                        "GET", "/api/v1/chat/stream?q=atlas-tools%25"
                    ) as stream:
                        assert stream.headers["content-type"] == "text/event-stream"
                        lines = stream.aiter_lines()
                        assert await anext(lines) == "data: first"
                        assert await anext(lines) == ""
                        assert await anext(lines) == "data: second"
                    assert [request.split(b" ")[1] for request in hits] == [
                        b"/health",
                        b"/api/v1/chat/stream?q=atlas-tools%25",
                    ]
            finally:
                if proc.returncode is None:
                    proc.terminate()
                await asyncio.wait_for(proc.wait(), timeout=5)
