"""Defensive shutdown checks: real pinned SDK/HTTPX/httpcore, no upstream socket."""

import asyncio
from collections.abc import AsyncIterator, Callable
from importlib.metadata import version
from unittest.mock import Mock, patch

import httpcore
import httpx
import openai
import pytest
from httpcore._backends.base import AsyncNetworkBackend, AsyncNetworkStream
from langfuse import openai as langfuse_openai
from starlette.types import Message

from app.agents import base
from app.agents.copilot.graph import CopilotAgent
from app.core.stream_lifecycle import OwnedStreamingResponse, PairedRequest, paired_request


class AcquisitionWire(AsyncNetworkStream):
    def __init__(self, *, pending: bool = False, on_close: Callable[[], None] | None = None) -> None:
        self.pending = pending
        self.on_close = on_close
        self.reading = asyncio.Event()
        self.read_cancelled = asyncio.Event()
        self.closing = asyncio.Event()
        self.release = asyncio.Event()
        self.closed = asyncio.Event()
        self.close_calls = 0

    async def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        self.reading.set()
        if self.pending:
            try:
                await asyncio.Future()
            except asyncio.CancelledError:
                self.read_cancelled.set()
                raise
        raise httpcore.ReadError('synthetic transport error before response headers')

    async def write(self, buffer: bytes, timeout: float | None = None) -> None:
        pass

    async def aclose(self) -> None:
        self.close_calls += 1
        self.closing.set()
        if self.on_close is not None:
            self.on_close()
        await self.release.wait()
        self.closed.set()


class _InertBackend(AsyncNetworkBackend):
    def __init__(self, wire: AcquisitionWire) -> None:
        self.wire = wire

    async def connect_tcp(
        self, host: str, port: int, timeout: float | None = None,
        local_address: str | None = None, socket_options: object = None,
    ) -> AsyncNetworkStream:
        assert (host, port) == ('fixture.invalid', 80)
        return self.wire


def acquisition_transport(wire: AcquisitionWire) -> httpx.AsyncHTTPTransport:
    transport = httpx.AsyncHTTPTransport(limits=httpx.Limits(max_keepalive_connections=0))
    # Replace only the wire; headers, pool lease and exception unwind are real.
    transport._pool._network_backend = _InertBackend(wire)
    return transport


@pytest.mark.asyncio
@pytest.mark.parametrize('configured_trace', [False, True], ids=['standard', 'configured-langfuse'])
@pytest.mark.parametrize(
    ('pending', 'trigger'),
    [(False, 'error-only'), (False, 'disconnect'), (False, 'stop'), (True, 'disconnect'), (True, 'stop')],
    ids=['error-control', 'error-disconnect', 'error-stop', 'pending-disconnect', 'pending-stop'],
)
async def test_basic_acquisition_retains_transport_close(
    pending: bool, trigger: str, configured_trace: bool, monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert tuple(version(pkg) for pkg in ('openai', 'httpx', 'httpcore', 'langfuse', 'anyio')) == (
        '2.38.0', '0.28.1', '1.0.9', '4.12.0', '4.13.0',
    )
    wire = AcquisitionWire(pending=pending)
    transport = acquisition_transport(wire)
    # Run the real configured client factory and Langfuse OpenAI wrapper;
    # only its telemetry sink and the SDK HTTP client's wire are inert.
    telemetry = Mock()
    monkeypatch.setattr(base, '_langfuse_client', None)
    monkeypatch.setattr(base, 'LangfuseGetClient', Mock(return_value=telemetry))
    monkeypatch.setattr(langfuse_openai, 'get_client', Mock(return_value=telemetry))
    for key in ('LANGFUSE_PUBLIC_KEY', 'LANGFUSE_SECRET_KEY', 'LANGFUSE_BASE_URL',
                'LANGFUSE_TRACING_ENABLED', 'LANGFUSE_SAMPLE_RATE'):
        # Track originally absent keys too: the real factory writes os.environ.
        monkeypatch.setenv(key, '')
        monkeypatch.delenv(key)
    monkeypatch.setattr(base.settings, 'langfuse_tracing_enabled', configured_trace)
    monkeypatch.setattr(base.settings, 'langfuse_public_key', 'synthetic')
    monkeypatch.setattr(base.settings, 'langfuse_secret_key', 'synthetic')
    factory_name = 'LangfuseAsyncOpenAI' if configured_trace else 'StandardAsyncOpenAI'
    sdk_type = getattr(base, factory_name)
    async with httpx.AsyncClient(transport=transport, trust_env=False) as http:
        with patch.object(base, factory_name, side_effect=lambda **kw: sdk_type(
            **kw, http_client=http, max_retries=0,
        )) as constructor:
            sdk = base.make_async_llm_client(
                agent_name='fixture-copilot', api_key='synthetic', base_url='http://fixture.invalid/v1',
            )
        constructor.assert_called_once()
        agent = Mock(spec=CopilotAgent, client=sdk)
        agent._model_chain.return_value = ['fixture']
        agent._openai_tools.return_value = []
        request = PairedRequest()
        disconnected = asyncio.Event()
        observed = asyncio.Event()

        async def receive() -> Message:
            await disconnected.wait()
            observed.set()
            return {'type': 'http.disconnect'}

        async def send(_: Message) -> None:
            pass

        async def body() -> AsyncIterator[str]:
            turn = await CopilotAgent._stream_one_turn(agent, [])
            for frame in turn['frames']:
                yield frame

        token = paired_request.set(request)
        try:
            owner = asyncio.create_task(OwnedStreamingResponse(body())({'type': 'http'}, receive, send))
        finally:
            paired_request.reset(token)

        try:
            async with asyncio.timeout(3):
                await wire.reading.wait()
                if pending:
                    assert not wire.closing.is_set()
                else:
                    await wire.closing.wait()
                if trigger == 'disconnect':
                    disconnected.set()
                    await observed.wait()
                elif trigger == 'stop':
                    request.cancel()
                if pending:
                    await wire.read_cancelled.wait()
                    await wire.closing.wait()
                if trigger != 'error-only':
                    done, _ = await asyncio.wait({owner}, timeout=0.04)
                    assert not done, 'ASGI owner returned before acquisition close settled'
                assert not wire.closed.is_set()
                wire.release.set()
                if trigger == 'error-only':
                    with pytest.raises(openai.APIConnectionError) as exc:
                        await owner
                    assert isinstance(exc.value.__cause__, httpx.ReadError)
                else:
                    await owner
                assert wire.closed.is_set() and wire.close_calls == 1
                assert not transport._pool.connections and not transport._pool._requests
                if configured_trace:
                    assert telemetry.start_observation.call_args.kwargs['name'] == 'fixture-copilot'
        finally:
            wire.release.set()
            disconnected.set()
            await asyncio.wait_for(asyncio.gather(owner, return_exceptions=True), 2)
