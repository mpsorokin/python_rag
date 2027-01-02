import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode

from app.core.tracing import request_tracer, span


def test_nested_traces_exclude_provider_errors() -> None:
    provider = TracerProvider()
    memory = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(memory))
    with (
        pytest.raises(ValueError),
        request_tracer(provider.get_tracer("test")),
        span("ask"),
        span("generation"),
    ):
        raise ValueError("private document text")
    child, parent = memory.get_finished_spans()
    assert child.parent == parent.context
    assert child.status.status_code == StatusCode.ERROR
    assert not child.events and not child.attributes
    provider.shutdown()
