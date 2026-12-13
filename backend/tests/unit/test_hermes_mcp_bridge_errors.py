"""Hermes MCP bridge: a broker 422 is invalid input, not a policy refusal (#606 P093).

Live P093 sent ``period="June"`` to ``aethos.delivery.resource_read_pack``. The broker
answered 422 ("period must be formatted YYYY-MM or Month YYYY"). The bridge dropped the
detail ("rejected ... with HTTP 422"), so the model reported it as an authorization
boundary and answered from unverified tenant-wide WIP. A real policy refusal is 403 and
is surfaced as ``policy_denied``; those two outcomes must stay distinguishable.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path
from typing import Any

import httpx
import pytest

_BRIDGE = Path(__file__).resolve().parents[3] / "integrations" / "hermes" / "aethos_mcp_server.py"


class _FakeFastMCP:
    def __init__(self, _name: str) -> None:
        pass

    def tool(self):
        return lambda fn: fn

    def run(self) -> None:  # pragma: no cover
        pass


@pytest.fixture
def bridge(monkeypatch: pytest.MonkeyPatch) -> Any:
    if importlib.util.find_spec("fastmcp") is None:
        fake = types.ModuleType("fastmcp")
        fake.FastMCP = _FakeFastMCP  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "fastmcp", fake)
    spec = importlib.util.spec_from_file_location("aethos_mcp_server_under_test", _BRIDGE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except ModuleNotFoundError:  # modern mcp.server.fastmcp absent, fastmcp stubbed above
        pytest.fail("bridge could not be imported")
    monkeypatch.setenv("AETHOS_HERMES_TOOL_TOKEN", "test-token")
    return module


def _route(monkeypatch: pytest.MonkeyPatch, bridge: Any, status: int, body: dict[str, Any]) -> None:
    real_client = httpx.AsyncClient

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json=body)

    def factory(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(bridge.httpx, "AsyncClient", factory)


async def test_422_returns_actionable_invalid_input_not_authorization(
    bridge: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    detail = "period must be formatted YYYY-MM or Month YYYY"
    _route(monkeypatch, bridge, 422, {"detail": detail})

    result = await bridge.aethos_delivery_resource_read_pack(
        "cts_x", employee_name="Alice", period="June"
    )

    assert result["invalid_input"] is True
    assert detail in result["error"]
    assert "not a permission" in result["error"].lower()
    assert "policy_denied" not in result


async def test_403_stays_a_policy_denial(bridge: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    _route(monkeypatch, bridge, 403, {"detail": "denied"})

    result = await bridge.aethos_delivery_resource_read_pack("cts_x", employee_name="Alice")

    assert result["policy_denied"] is True
    assert "invalid_input" not in result


async def test_other_broker_errors_still_raise(
    bridge: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _route(monkeypatch, bridge, 503, {"detail": "unavailable"})

    with pytest.raises(RuntimeError, match="HTTP 503"):
        await bridge.aethos_delivery_resource_read_pack("cts_x")


async def test_period_format_is_documented_on_the_tool(bridge: Any) -> None:
    doc = bridge.aethos_delivery_resource_read_pack.__doc__ or ""
    assert "YYYY-MM" in doc
    assert "year" in doc.lower()
