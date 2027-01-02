"""POST event streams with backpressure and disconnect monitoring on all ASGI versions."""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from uuid import UUID

from fastapi import Response
from starlette.types import Receive, Scope, Send

from app.core.exceptions import AppError
from app.modules.search.schemas import AskResponse
from app.rag.pipeline import Emit

logger = logging.getLogger(__name__)
HEARTBEAT_SECONDS = 15


def sse(event: str, data: dict[str, object]) -> bytes:
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return f"event: {event}\ndata: {payload}\n\n".encode()


class EventStream(Response):
    media_type = "text/event-stream"

    def __init__(
        self,
        generate: Callable[[Emit], Awaitable[AskResponse]],
        message_id: UUID,
        cancel: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self.generate = generate
        self.message_id = str(message_id)
        self.cancel = cancel
        self.status_code = 200
        self.background = None
        self.init_headers({"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        lock = asyncio.Lock()

        async def write(data: bytes) -> None:
            async with lock:
                try:
                    await send({"type": "http.response.body", "body": data, "more_body": True})
                except OSError:
                    raise ConnectionAbortedError from None

        async def emit(name: str, data: dict[str, object]) -> None:
            await write(sse(name, data))

        async def produce() -> None:
            try:
                result = await self.generate(emit)
            except ConnectionAbortedError:
                raise
            except AppError as exc:
                await emit(
                    "error",
                    {"code": exc.code, "message": exc.message, "message_id": self.message_id},
                )
            except Exception:
                logger.exception("stream_failed")
                await emit(
                    "error",
                    {
                        "code": "internal_error",
                        "message": "Internal server error",
                        "message_id": self.message_id,
                    },
                )
            else:
                await emit(
                    "completed", {"message_id": self.message_id, **result.model_dump(mode="json")}
                )

        async def disconnected() -> None:
            while (await receive())["type"] != "http.disconnect":
                pass

        async def heartbeat() -> None:
            while True:
                await asyncio.sleep(HEARTBEAT_SECONDS)
                await write(b": heartbeat\n\n")

        # A separate receive task also detects disconnects while the provider is silent.
        tasks: list[asyncio.Task[None]] = []
        complete = False
        try:
            await send({"type": "http.response.start", "status": 200, "headers": self.raw_headers})
            generation = asyncio.create_task(produce())
            listener = asyncio.create_task(disconnected())
            tasks = [generation, listener, asyncio.create_task(heartbeat())]
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            if generation.done() and not generation.cancelled():
                generation.result()
                complete = True
        except OSError:
            pass
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if not complete and self.cancel:
                await asyncio.shield(self.cancel())
        if complete:
            try:
                await send({"type": "http.response.body", "body": b"", "more_body": False})
            except OSError:
                return
            if self.background is not None:
                await self.background()
