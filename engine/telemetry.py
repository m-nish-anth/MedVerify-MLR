"""Opt-in local OpenTelemetry spans. No body, prompt, SQL, user or session data."""

import json
import logging
import os
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from time import time_ns

from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult

_lock = threading.Lock()
_trace: ContextVar[str | None] = ContextVar("medverify_trace", default=None)
FIELDS = frozenset(
    {
        "run_id",
        "request_id",
        "scope_digest",
        "model_mode",
        "disposition",
        "policy",
        "calls",
        "repairs",
        "queue_ms",
        "source_digest",
        "attempts",
        "stage",
        "success",
    }
)


class LocalFile(SpanExporter):
    """Export only allowlisted application tags, including on exceptions."""

    def __init__(self, path: Path):
        self.path = path

    def export(self, spans):
        try:
            with _lock:
                self.path.parent.mkdir(exist_ok=True, parents=True)
                with self.path.open("a", encoding="utf8") as stream:
                    for span in spans:
                        record = dict(
                            trace_id=f"{span.context.trace_id:032x}",
                            span_id=f"{span.context.span_id:016x}",
                            parent=f"{span.parent.span_id:016x}" if span.parent else None,
                            name=span.name,
                            at=datetime.fromtimestamp(span.start_time / 1e9, UTC).isoformat(),
                            duration_ms=round((span.end_time - span.start_time) / 1e6, 3),
                            tags={k: v for k, v in (span.attributes or {}).items() if k in FIELDS},
                        )
                        stream.write(json.dumps(record, separators=(",", ":")) + "\n")
            return SpanExportResult.SUCCESS
        except OSError:
            logging.getLogger(__name__).warning("Local trace unavailable")
            return SpanExportResult.FAILURE


@lru_cache(maxsize=4)
def _tracer(destination):
    provider = TracerProvider(resource=Resource({"service.name": "medverify"}), shutdown_on_exit=False)
    provider.add_span_processor(SimpleSpanProcessor(LocalFile(Path(destination))))
    return provider.get_tracer("medverify.worker", "2")


@contextmanager
def span(name: str, *, start_ns: int | None = None, **tags):
    destination = os.getenv("TRACE_FILE")
    if not destination:
        yield {}
        return
    start = start_ns or time_ns()
    tracer = _tracer(destination)
    with tracer.start_as_current_span(
        name, start_time=start, record_exception=False, set_status_on_exception=False
    ) as current:
        tags["success"] = False
        try:
            yield tags
            tags["success"] = True
        finally:
            current.set_attributes({k: v for k, v in tags.items() if k in FIELDS and v is not None})
