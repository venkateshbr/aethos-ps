"""Offline regression probes through real pinned transport and SDK paths."""
import asyncio
import atexit
import signal
import sys
import time
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, Mock, patch

import httpx
import pytest
from fastapi import FastAPI
from openai import AsyncOpenAI
from starlette.types import Message

from app import green530, main
from app.agents import base
from app.agents.copilot.graph import CopilotAgent
from app.core.stream_lifecycle import OwnedStreamingResponse, PairedRequest, paired_request
from app.services.hermes_client import HermesClient
from app.workers import procrastinate_app
from tests.unit.test_green530_lifecycle import pair as pair


@pytest.mark.parametrize('trigger', ['signal', 'deadline'])
@pytest.mark.parametrize('result', ['settled', 'errored', 'blocked'])
async def test_open_error_already_rolling_back(
    pair: Any, monkeypatch: pytest.MonkeyPatch, trigger: str, result: str,
) -> None:
    _, sockets, _, handlers = pair
    entered, release, interrupted = (asyncio.Event() for _ in range(3))
    open_error = RuntimeError('inert open failure')
    rollback_error = ValueError('inert rollback failure')

    async def close():
        entered.set()
        try:
            await release.wait()
        except asyncio.CancelledError:
            interrupted.set()
            raise
        if result == 'errored':
            raise rollback_error

    class HardStop(Exception):
        pass

    def fail(phase):
        raise HardStop(phase)

    queue = Mock(open_async=AsyncMock(side_effect=open_error), close_async=AsyncMock(side_effect=close))
    monkeypatch.setattr(procrastinate_app, 'app', queue)
    monkeypatch.setattr(main.settings, 'database_url', 'postgresql://fixture.invalid/synthetic')
    monkeypatch.setattr(green530, 'create_web_app', lambda: FastAPI(lifespan=main.lifespan))
    monkeypatch.setattr(green530, 'STARTUP_SECONDS', 0.03)
    monkeypatch.setattr(green530, 'TEARDOWN_SECONDS', 0.18)
    monkeypatch.setattr(green530, '_failed_stop', fail)
    task = asyncio.create_task(green530.serve('10.1.2.3'))
    try:
        async with asyncio.timeout(2):
            await entered.wait()
            if trigger == 'signal':
                handlers[signal.SIGTERM]()
            await asyncio.sleep(0.07)
            assert not task.done() and not interrupted.is_set()
            assert all(sock.fileno() == -1 for sock in sockets)
            if result == 'blocked':
                with pytest.raises(HardStop, match='queue rollback'):
                    await task
            else:
                release.set()
                with pytest.raises(RuntimeError, match='inert open failure') as caught:
                    await task
                assert caught.value is open_error
                if result == 'errored':
                    assert rollback_error in caught.value.__cause__.exceptions
            queue.close_async.assert_awaited_once()
            assert not interrupted.is_set()
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)
        # A test double for os._exit deliberately leaves the actual lifespan alive.
        lifespans = [t for t in asyncio.all_tasks() if t.get_name() == 'green530 lifespan']
        await asyncio.gather(*lifespans, return_exceptions=True)


@pytest.mark.parametrize('trigger', ['disconnect', 'stop', 'expiry'])
@pytest.mark.parametrize('terminator', [b'', b'data: [DONE]\n\n'])
async def test_basic_pinned_sdk_close(monkeypatch, trigger, terminator):
    entered, release, settled, disconnected, observed = (asyncio.Event() for _ in range(5))

    class Bytes(httpx.AsyncByteStream):
        close_calls = 0

        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield b'data: {"id":"fixture","model":"fixture","choices":[{"index":0,"delta":{"content":"hello"}}]}\n\n'
            if terminator:
                yield terminator

        async def aclose(self) -> None:
            self.close_calls += 1
            entered.set()
            await release.wait()
            settled.set()

    async def send(message: Message) -> None:
        pass

    async def receive() -> Message:
        await disconnected.wait()
        observed.set()
        return {'type': 'http.disconnect'}

    body_bytes = Bytes()
    transport = httpx.MockTransport(lambda _: httpx.Response(200, stream=body_bytes))
    async with httpx.AsyncClient(transport=transport, trust_env=False) as http_client:
        client = AsyncOpenAI(api_key='synthetic', base_url='https://fixture.invalid', http_client=http_client)
        agent = Mock(spec=CopilotAgent, client=client)
        agent._model_chain.return_value = ['fixture']
        agent._openai_tools.return_value = []

        async def body() -> AsyncIterator[str]:
            turn = await CopilotAgent._stream_one_turn(agent, [])
            assert turn['text'] == 'hello'
            for frame in turn['frames']:
                yield frame

        request = PairedRequest()
        token = paired_request.set(request)
        response = OwnedStreamingResponse(body())
        task = asyncio.create_task(response({'type': 'http'}, receive, send))
        try:
            async with asyncio.timeout(2):
                await entered.wait()
                if trigger == 'expiry':
                    class HardStop(Exception):
                        pass

                    def fail(phase):
                        raise HardStop(phase)

                    monkeypatch.setattr(green530, 'DRAIN_SECONDS', 0.01)
                    monkeypatch.setattr(green530, 'FINALIZER_SECONDS', 0.01)
                    monkeypatch.setattr(green530, '_failed_stop', fail)
                    with pytest.raises(HardStop, match='request finalizers'):
                        await green530._drain({task: request})
                elif trigger == 'disconnect':
                    disconnected.set()
                    await observed.wait()
                else:
                    request.cancel()
                await asyncio.sleep(0.04)
                assert not task.done() and not settled.is_set()
        finally:
            release.set()
            await asyncio.gather(task, return_exceptions=True)
            paired_request.reset(token)
        assert settled.is_set() and body_bytes.close_calls == 1


async def test_paired_telemetry_false_is_failure_and_provider_still_shuts_down(monkeypatch):
    from langfuse._client.resource_manager import LangfuseResourceManager

    resource = Mock(spec=LangfuseResourceManager)
    resource.tracer_provider = Mock()
    resource.tracer_provider.force_flush.return_value = False
    resource._score_ingestion_queue = Mock()
    resource._media_upload_queue = Mock()
    resource.flush.side_effect = lambda: LangfuseResourceManager.flush(resource)
    resource.shutdown.side_effect = lambda: LangfuseResourceManager.shutdown(resource)
    monkeypatch.setattr(base, '_langfuse_client', SimpleNamespace(_resources=resource, shutdown=resource.shutdown))
    # The marker is set by paired startup only for a provider it created.
    monkeypatch.setattr(base, '_owned_langfuse_provider', resource.tracer_provider, raising=False)
    monkeypatch.setattr(main.settings, 'database_url', '')
    app = FastAPI()
    app.state.green530_paired = True
    with pytest.RaisesGroup(pytest.RaisesGroup(pytest.RaisesExc(RuntimeError, match='force_flush'))):
        async with main.lifespan(app):
            pass
    resource.tracer_provider.force_flush.assert_called_once()
    resource._score_ingestion_queue.join.assert_called_once()
    resource._media_upload_queue.join.assert_called_once()
    resource._stop_and_join_consumer_threads.assert_called_once()
    resource.tracer_provider.shutdown.assert_called_once()


@pytest.mark.parametrize(
    ('mode', 'code', 'marker'),
    [('hermes', 70, 'request finalizers'), ('basic', 70, 'request finalizers'),
     ('basic-acquisition', 70, 'request finalizers'),
     ('sdk-ok', 0, ''), ('sdk-false', 1, 'failure_phase=telemetry force_flush'),
     ('sdk-block', 70, 'telemetry provider shutdown'),
     ('sdk-queue-fail-block', 70, 'failure_phase=queue teardown'),
     ('sdk-flush-fail-block', 70, 'failure_phase=telemetry force_flush'),
     ('sdk-both-fail-block', 70, 'failure_phase=queue teardown'),
     ('atexit', 70, 'process exit')],
)
async def test_actual_cli_exit(mode: str, code: int, marker: str) -> None:
    child = await asyncio.create_subprocess_exec(
        sys.executable, '-m', 'tests.unit.test_green530_residual', mode,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(child.communicate(), 18)
        assert child.returncode == code, (stdout, stderr)
        assert marker in stderr.decode()
        if mode in ('hermes', 'basic', 'basic-acquisition'):
            assert b'byte close entered' in stdout and b'teardown entered' not in stdout
            assert b'atexit entered' not in stdout
        elif mode.startswith('sdk'):
            assert b'provider shutdown entered' in stdout
            assert stdout.count(b'provider shutdown entered') == 1
            assert (b'atexit entered' in stdout) is (code != 70)
            if mode.endswith('fail-block'):
                assert b'phase=telemetry provider shutdown; trigger=SIGTERM' in stderr
                expected_type = b'RuntimeError' if 'flush' in mode else b'LookupError'
                assert b'primary_type=' + expected_type + b';' in stderr
                assert b'fixture-private-detail' not in stderr
                assert stdout.count(b'queue close entered') == 1
                if mode == 'sdk-both-fail-block':
                    assert b'secondary=telemetry force_flush/-/RuntimeError' in stderr
        else:
            assert b'atexit entered' in stdout
    finally:
        if child.returncode is None:
            child.kill()
            await child.wait()


def _exit_fixture(mode: str) -> None:
    from contextlib import asynccontextmanager

    from langfuse import Langfuse
    from langfuse import openai as langfuse_openai
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    def exit_hook() -> None:
        print('atexit entered', flush=True)
        if mode == 'atexit':
            time.sleep(2)

    atexit.register(exit_hook)
    mock_client = None

    @asynccontextmanager
    async def mock_lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        print('teardown entered', flush=True)
        if mock_client is not None:
            await mock_client.aclose()

    web = FastAPI(lifespan=main.lifespan if mode.startswith('sdk') else mock_lifespan)

    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            if mode == 'hermes':
                yield b'data: {"delta":"fixture"}\n\n'
            else:
                yield b'data: [DONE]\n\n'

        async def aclose(self) -> None:
            stop_on_close()
            await asyncio.Future()

    def stop_on_close() -> None:
        print('byte close entered', flush=True)
        signal.raise_signal(signal.SIGTERM)

    async def fixture_app(scope, receive, send):
        nonlocal mock_client
        if mode == 'basic-acquisition':
            from tests.unit.test_basic_acquisition_ownership import (
                AcquisitionWire,
                acquisition_transport,
            )

            transport = acquisition_transport(AcquisitionWire(on_close=stop_on_close))
        else:
            transport = httpx.MockTransport(lambda _: httpx.Response(200, stream=Stream()))
        http = httpx.AsyncClient(base_url='https://fixture.invalid', transport=transport, trust_env=False)
        mock_client = http
        if mode == 'hermes':
            hermes = HermesClient(base_url='https://fixture.invalid', api_key='synthetic')
            with patch.object(hermes, '_new_client', return_value=http):
                await OwnedStreamingResponse(hermes.stream_response(
                    input_text='fixture', conversation='fixture', instructions='fixture',
                ))(scope, receive, send)
        else:
            if mode == 'basic-acquisition':
                sdk = AsyncOpenAI(
                    api_key='synthetic', base_url='http://fixture.invalid/v1', http_client=http, max_retries=0,
                )
            else:
                sdk = AsyncOpenAI(api_key='synthetic', http_client=http)
            agent = Mock(spec=CopilotAgent, client=sdk)
            agent._model_chain.return_value = ['fixture']
            agent._openai_tools.return_value = []

            async def chunks() -> AsyncIterator[str]:
                turn = await CopilotAgent._stream_one_turn(agent, [])
                for frame in turn['frames']:
                    yield frame

            await OwnedStreamingResponse(chunks())(scope, receive, send)

    real_server = green530._server

    def server(app, ready, tls, active):
        instance = real_server(fixture_app, ready, tls, active)

        async def listen(sockets: Any = None) -> None:
            instance.started = True
            if app is web:
                while not ready.is_set():
                    await asyncio.sleep(0.001)
                if mode.startswith('sdk'):
                    base._initialise_langfuse_client()
                    provider = base._owned_langfuse_provider
                    assert provider is not None
                    original_shutdown = provider.shutdown

                    def shutdown() -> None:
                        print('provider shutdown entered', flush=True)
                        if mode.endswith('block'):
                            time.sleep(4)
                        original_shutdown()

                    # The provider originally registered original_shutdown.
                    atexit.unregister(original_shutdown)
                    atexit.register(shutdown)
                    provider._atexit_handler = shutdown
                    provider.shutdown = shutdown
                    if mode in ('sdk-false', 'sdk-flush-fail-block', 'sdk-both-fail-block'):
                        provider.force_flush = lambda: False
                    signal.raise_signal(signal.SIGTERM)
                elif mode == 'atexit':
                    signal.raise_signal(signal.SIGTERM)
                else:
                    async def receive() -> Message:
                        return await asyncio.Future()

                    async def invoke() -> None:
                        app_entry: Any = instance.config.app
                        await app_entry({'type': 'http'}, receive, AsyncMock())

                    # Retained by the real paired ownership table after it enters.
                    request_tasks.append(asyncio.create_task(invoke()))
            while not instance.should_exit:
                await asyncio.sleep(0.001)

        instance.serve = listen
        return instance

    def langfuse() -> Langfuse:
        return Langfuse(
            public_key='synthetic', secret_key='synthetic', base_url='https://fixture.invalid',
            span_exporter=InMemorySpanExporter(),
        )

    async def close_queue() -> None:
        print('queue close entered', flush=True)
        if mode in ('sdk-queue-fail-block', 'sdk-both-fail-block'):
            raise LookupError('fixture-private-detail')

    request_tasks: list[asyncio.Task[None]] = []
    queue = SimpleNamespace(open_async=AsyncMock(), close_async=close_queue)
    sys.argv = [sys.argv[0], '--broker-ip', '10.1.2.3']
    with (patch.multiple(
        green530, create_web_app=lambda: web, create_broker_app=FastAPI,
        _bind=lambda *_: Mock(), _server=server, broker_tls_context=Mock(),
        DRAIN_SECONDS=0.04, FINALIZER_SECONDS=0.04, TEARDOWN_SECONDS=0.6,
        WORKER_STOP_SECONDS=0.2, EXIT_SECONDS=0.2,
    ), patch.object(green530.settings, 'aethos_hermes_tool_token', 'synthetic'),
          patch.object(main.settings, 'database_url', 'postgresql://fixture.invalid' if mode.startswith('sdk') else ''),
          patch.object(procrastinate_app, 'app', queue),
          patch.object(base, 'LangfuseGetClient', langfuse),
          patch.object(langfuse_openai, 'get_client', Mock())):
        green530.main()


if __name__ == '__main__':
    _exit_fixture(sys.argv[1])
