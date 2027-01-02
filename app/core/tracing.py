"""Opt-in OTLP. Do not send request data, SQL, exception strings or stack traces."""

import asyncio
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar

from opentelemetry.trace import NoOpTracer, StatusCode, Tracer

_NOOP = NoOpTracer()
_tracer: ContextVar[Tracer] = ContextVar("rag_tracer", default=_NOOP)


@asynccontextmanager
async def exporter(endpoint: str) -> AsyncIterator[Tracer]:
    if not endpoint:
        yield NoOpTracer()
        return
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(resource=Resource.create({"service.name": "knowledgehub-api"}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
    try:
        yield provider.get_tracer("knowledgehub")
    finally:
        await asyncio.to_thread(provider.shutdown)


@contextmanager
def request_tracer(tracer: Tracer) -> Iterator[None]:
    token = _tracer.set(tracer)
    try:
        yield
    finally:
        _tracer.reset(token)


@contextmanager
def span(name: str) -> Iterator[None]:
    with _tracer.get().start_as_current_span(
        "rag." + name, record_exception=False, set_status_on_exception=False
    ) as current:
        try:
            yield
        except BaseException:
            current.set_status(StatusCode.ERROR)
            raise
