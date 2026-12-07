"""Offline regression probes through real pinned transport and SDK paths."""
import asyncio
import signal
from collections.abc import AsyncIterator
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastapi import FastAPI
from openai import AsyncOpenAI
from starlette.types import Message

from app import green530, main
from app.agents import base
from app.agents.copilot.graph import CopilotAgent
from app.core.stream_lifecycle import OwnedStreamingResponse, PairedRequest, paired_request
from app.workers import procrastinate_app
from tests.unit.test_green530_lifecycle import pair  # noqa: F401


@pytest.mark.parametrize('trigger', ['signal', 'deadline'])
@pytest.mark.parametrize('result', ['settled', 'errored', 'blocked'])
async def test_open_error_already_rolling_back(pair, monkeypatch, trigger, result):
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
        agent = SimpleNamespace(client=client, _model_chain=lambda: ['fixture'], _openai_tools=list)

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
    with pytest.raises(Exception, match='force_flush'):
        async with main.lifespan(app):
            pass
    resource.tracer_provider.force_flush.assert_called_once()
    resource._score_ingestion_queue.join.assert_called_once()
    resource._media_upload_queue.join.assert_called_once()
    resource._stop_and_join_consumer_threads.assert_called_once()
    resource.tracer_provider.shutdown.assert_called_once()
