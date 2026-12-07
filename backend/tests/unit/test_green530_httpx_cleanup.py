"""Offline ownership checks with the pinned HTTPX response iterator intact."""

import asyncio
from collections.abc import AsyncIterator

import httpx
import pytest
from anyio import CancelScope
from starlette.types import Message

from app import green530
from app.core.stream_lifecycle import OwnedStreamingResponse, PairedRequest, paired_request
from app.services.hermes_client import HermesClient


class InertSSE(httpx.AsyncByteStream):
    def __init__(self, mode: str) -> None:
        self.mode = mode
        self.started = asyncio.Event()
        self.reading = asyncio.Event()
        self.release = asyncio.Event()
        self.settled = asyncio.Event()
        self.close_calls = 0

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield b'data: {"type":"response.output_text.delta","delta":"fixture"}\n\n'
        if self.mode == "read_error":
            # Mirror pinned httpcore: it may await shielded cleanup before
            # returning the original read error to HTTPX.
            with CancelScope(shield=True):
                await self.settle()
        if self.mode in {"read_error", "outer_exit"}:
            raise httpx.ReadError("inert body failure")
        if self.mode == "blocked_read":
            self.reading.set()
            await asyncio.Future()

    async def settle(self) -> None:
        self.started.set()
        await self.release.wait()
        self.settled.set()

    async def aclose(self) -> None:
        self.close_calls += 1
        if self.mode != "read_error":
            await self.settle()


@pytest.fixture
async def response_under_test(
    monkeypatch: pytest.MonkeyPatch, mode: str,
) -> AsyncIterator[tuple[InertSSE, PairedRequest, asyncio.Event, asyncio.Task[None]]]:
    upstream = InertSSE(mode)

    async def respond(request: httpx.Request) -> httpx.Response:
        if mode == "headers":
            # Model entry succeeding after a shielded transport operation.
            with CancelScope(shield=True):
                await upstream.settle()
        return httpx.Response(200, stream=upstream)

    transport = httpx.MockTransport(respond)
    # Replace only the network transport; keep AsyncClient.stream and the
    # real Response.aiter_lines -> aiter_raw -> aclose implementation.
    hermes = HermesClient(base_url="http://fixture.invalid", api_key="")
    monkeypatch.setattr(hermes, "_new_client", lambda: httpx.AsyncClient(
        base_url=hermes.base_url, transport=transport, trust_env=False,
    ))
    disconnect = asyncio.Event()

    async def receive() -> Message:
        await disconnect.wait()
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
    finally:
        paired_request.reset(token)
    try:
        yield upstream, request, disconnect, task
    finally:
        upstream.release.set()
        disconnect.set()
        await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 2)


@pytest.mark.parametrize("mode", ["eof", "read_error", "outer_exit", "blocked_read", "headers"])
@pytest.mark.parametrize("trigger", ["disconnect", "paired_stop"])
async def test_real_httpx_cleanup_stays_owned_until_settlement(
    response_under_test: tuple[InertSSE, PairedRequest, asyncio.Event, asyncio.Task[None]],
    trigger: str,
) -> None:
    upstream, request, disconnect, task = response_under_test
    async with asyncio.timeout(2):
        if upstream.mode == "blocked_read":
            await upstream.reading.wait()
        else:
            await upstream.started.wait()
        if trigger == "disconnect":
            disconnect.set()
        else:
            request.cancel()
        await upstream.started.wait()
        # Give the request time to handle the stop without releasing close.
        done, _ = await asyncio.wait({task}, timeout=0.03)
        assert not done and not upstream.settled.is_set()
        upstream.release.set()
        await task
    assert upstream.settled.is_set() and upstream.close_calls == 1


@pytest.mark.parametrize("mode", ["eof", "read_error", "outer_exit"])
async def test_real_httpx_keeps_original_outcome_without_stop(
    response_under_test: tuple[InertSSE, PairedRequest, asyncio.Event, asyncio.Task[None]],
) -> None:
    upstream, _, _, task = response_under_test
    async with asyncio.timeout(2):
        await upstream.started.wait()
        upstream.release.set()
        if upstream.mode == "eof":
            await task
        else:
            with pytest.raises(httpx.ReadError, match="inert body failure"):
                await task
    assert upstream.settled.is_set() and upstream.close_calls == 1


@pytest.mark.parametrize("mode", ["eof", "read_error"])
async def test_paired_drain_fails_with_real_httpx_cleanup_still_owned(
    response_under_test: tuple[InertSSE, PairedRequest, asyncio.Event, asyncio.Task[None]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    upstream, request, _, task = response_under_test
    monkeypatch.setattr(green530, "DRAIN_SECONDS", 0)
    monkeypatch.setattr(green530, "FINALIZER_SECONDS", 0.03)

    class FailedStop(Exception):
        pass

    def fail(phase: str) -> None:
        raise FailedStop(phase)

    monkeypatch.setattr(green530, "_failed_stop", fail)
    async with asyncio.timeout(2):
        await upstream.started.wait()
        with pytest.raises(FailedStop, match="request finalizers"):
            await green530._drain({task: request})
        assert not task.done() and not upstream.settled.is_set()
        upstream.release.set()
        await task
    assert upstream.settled.is_set() and upstream.close_calls == 1
