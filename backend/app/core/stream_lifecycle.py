"""Keep suspended SSE producers owned by the ASGI request until closed."""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar

from anyio import CancelScope
from starlette.responses import Response, StreamingResponse
from starlette.types import ASGIApp, Receive, Scope, Send


class PairedRequest:
    endpoint_task: asyncio.Task[None] | None = None
    closing = False

    def cancel(self) -> None:
        self.closing = True
        if self.endpoint_task is not None:
            self.endpoint_task.cancel()


paired_request: ContextVar[PairedRequest | None] = ContextVar("green530_paired_request", default=None)


class PairedRequestBoundary:
    """Innermost user middleware, inside the outer AnyIO middleware groups."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        request = paired_request.get()
        if request is None:
            await self.app(scope, receive, send)
            return
        if request.closing:
            # The supervisor already cancelled admission, even if outer
            # middleware was still running and had not reached this point.
            await Response(status_code=503)(scope, receive, send)
            return
        request.endpoint_task = asyncio.current_task()
        try:
            await self.app(scope, receive, send)
        finally:
            request.endpoint_task = None


async def owned_to_thread[**P, T](fn: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    """Join a green request's non-cancellable sync report before releasing it."""
    if paired_request.get() is None:
        return await asyncio.to_thread(fn, *args, **kwargs)
    work = asyncio.create_task(asyncio.to_thread(fn, *args, **kwargs))
    try:
        return await asyncio.shield(work)
    except asyncio.CancelledError:
        with CancelScope(shield=True):
            await asyncio.gather(work, return_exceptions=True)
        raise


@asynccontextmanager
async def closing_stream[T](stream: AsyncIterator[T]) -> AsyncIterator[AsyncIterator[T]]:
    try:
        yield stream
    finally:
        close = getattr(stream, "aclose", None) if paired_request.get() else None
        if close is not None:
            await close()


class OwnedStreamingResponse(StreamingResponse):
    """For paired green, cancel once and join; no detached generator cleanup.

    Starlette's disconnect cancel scope can interrupt awaited finalizers with
    repeated cancellation. The paired launcher imposes the outer hard bound.
    """

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def stream() -> None:
            async with closing_stream(aiter(self.body_iterator)):
                await self.stream_response(send)

        producer = asyncio.create_task(stream())
        disconnect = asyncio.create_task(self.listen_for_disconnect(receive))
        try:
            done, _ = await asyncio.wait((producer, disconnect), return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            for task in (producer, disconnect):
                if not task.done():
                    task.cancel()
            join = asyncio.gather(producer, disconnect, return_exceptions=True)
            with CancelScope(shield=True):
                try:
                    await asyncio.shield(join)
                except asyncio.CancelledError:
                    # Stop can arrive while already joining after disconnect.
                    # Do not cancel the producer again while it is unwinding.
                    await join
                    raise
        if self.background is not None:
            await self.background()
