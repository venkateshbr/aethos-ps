"""Keep suspended SSE producers owned by the ASGI request until closed."""

import asyncio
from collections.abc import AsyncIterator, Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import AbstractAsyncContextManager, asynccontextmanager, contextmanager
from contextvars import ContextVar

from anyio import CancelScope
from starlette.responses import Response, StreamingResponse
from starlette.types import ASGIApp, Receive, Scope, Send


class PairedRequest:
    def __init__(self) -> None:
        self.endpoint_task: asyncio.Task[None] | None = None
        self.streaming = False
        self.cleaning = 0
        self.stop_stream = asyncio.Event()
        self.offloads: set[asyncio.Future[None]] = set()

    def cancel(self) -> None:
        self.stop_stream.set()
        if self.endpoint_task is not None and not self.streaming:
            self.endpoint_task.cancel()

    async def join_offloads(self) -> None:
        cancelled = False
        with CancelScope(shield=True):
            while self.offloads:
                try:
                    await asyncio.wait(tuple(self.offloads))
                except asyncio.CancelledError:
                    # Raw cancellation ignores AnyIO shielding. Keep ownership
                    # even then; the paired supervisor supplies the hard bound.
                    cancelled = True
        if cancelled:
            raise asyncio.CancelledError


paired_request: ContextVar[PairedRequest | None] = ContextVar("green530_paired_request", default=None)


class PairedThreadPool(ThreadPoolExecutor):
    """Track real completion of request-owned asyncio default-executor work.

    asyncio.to_thread and run_in_executor(None, ...) submit in the caller's
    context. Their asyncio futures can report cancellation while a DB call
    is still running. Use a separate completion marker from the actual future.
    """

    def submit[**P, T](self, fn: Callable[P, T], /, *args: P.args, **kwargs: P.kwargs) -> Future[T]:
        request = paired_request.get()
        work = super().submit(fn, *args, **kwargs)
        if request is not None:
            loop = asyncio.get_running_loop()
            done = loop.create_future()
            request.offloads.add(done)

            def finished() -> None:
                request.offloads.remove(done)
                done.set_result(None)

            work.add_done_callback(lambda _: loop.call_soon_threadsafe(finished))
        return work


class PairedRequestBoundary:
    """Innermost user middleware, inside the outer AnyIO middleware groups."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        request = paired_request.get()
        if request is None:
            await self.app(scope, receive, send)
            return
        if request.stop_stream.is_set():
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


@contextmanager
def stream_cleanup() -> Iterator[None]:
    """Protect awaited SSE cleanup from a stop that arrives during that cleanup."""
    if paired_request.get() is None:
        yield
    else:
        request = paired_request.get()
        assert request is not None
        request.cleaning += 1
        with CancelScope(shield=True):
            try:
                yield
            finally:
                request.cleaning -= 1


@asynccontextmanager
async def closing_context[T](cm: AbstractAsyncContextManager[T]) -> AsyncIterator[T]:
    """Keep the original task/context for transport entry and shield only exit."""
    value = await cm.__aenter__()
    try:
        yield value
    except BaseException as exc:
        with stream_cleanup():
            if not await cm.__aexit__(type(exc), exc, exc.__traceback__):
                raise
    else:
        with stream_cleanup():
            await cm.__aexit__(None, None, None)


@asynccontextmanager
async def closing_stream[T](stream: AsyncIterator[T]) -> AsyncIterator[AsyncIterator[T]]:
    try:
        yield stream
    finally:
        close = getattr(stream, "aclose", None) if paired_request.get() else None
        if close is not None:
            with stream_cleanup():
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
        request = paired_request.get()
        assert request is not None
        request.streaming = True
        stop = asyncio.create_task(request.stop_stream.wait())
        tasks = (producer, disconnect, stop)
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            if not producer.done() and not request.cleaning:
                producer.cancel()
            disconnect.cancel()
            stop.cancel()
            join = asyncio.gather(*tasks, return_exceptions=True)
            cancelled = False
            with CancelScope(shield=True):
                while not join.done():
                    try:
                        await asyncio.shield(join)
                    except asyncio.CancelledError:
                        cancelled = True
            if cancelled:
                raise asyncio.CancelledError
        if self.background is not None:
            await self.background()
