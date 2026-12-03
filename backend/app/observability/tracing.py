"""Dependency-free OpenTelemetry-compatible async tracing using contextvars."""

from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
import re
import time
from typing import Any, Iterator
from uuid import uuid4

_TRACE_ID_CTX: ContextVar[str | None] = ContextVar("rp_trace_id", default=None)
_SPAN_ID_CTX: ContextVar[str | None] = ContextVar("rp_span_id", default=None)
_PARENT_SPAN_ID_CTX: ContextVar[str | None] = ContextVar("rp_parent_span_id", default=None)

_W3C_TRACEPARENT_RE = re.compile(
    r"^00-([0-9a-f]{32})-([0-9a-f]{16})-[0-9a-f]{2}$"
)


def new_trace_id() -> str:
    """Generate a W3C Trace Context compatible 128-bit (32 hex char) trace ID."""
    return uuid4().hex


def new_span_id() -> str:
    """Generate a W3C Trace Context compatible 64-bit (16 hex char) span ID."""
    return uuid4().hex[:16]


def get_trace_id() -> str | None:
    return _TRACE_ID_CTX.get()


def get_span_id() -> str | None:
    return _SPAN_ID_CTX.get()


def get_parent_span_id() -> str | None:
    return _PARENT_SPAN_ID_CTX.get()


def parse_traceparent(header_value: str | None) -> tuple[str, str] | None:
    """Parse valid W3C traceparent header returning (trace_id, parent_span_id) or None."""
    if not header_value:
        return None
    match = _W3C_TRACEPARENT_RE.fullmatch(header_value.strip().lower())
    if not match:
        return None
    trace_id, parent_span_id = match.group(1), match.group(2)
    if trace_id == "0" * 32 or parent_span_id == "0" * 16:
        return None
    return trace_id, parent_span_id


def format_traceparent(trace_id: str | None, span_id: str | None) -> str | None:
    """Format current trace context into W3C traceparent response header."""
    if not trace_id or not span_id:
        return None
    return f"00-{trace_id}-{span_id}-01"


@dataclass(slots=True)
class TraceSpan:
    """Completed or in-flight span record using sanitized bounded attributes."""

    trace_id: str
    span_id: str
    parent_span_id: str | None
    name: str
    start_perf: float
    end_perf: float | None = None
    duration_ms: float | None = None
    status: str = "OK"
    attributes: dict[str, str | int | float | bool] = field(default_factory=dict)

    def set_attribute(self, key: str, value: str | int | float | bool) -> None:
        if len(self.attributes) < 20:
            self.attributes[key[:48]] = value[:120] if isinstance(value, str) else value

    def to_summary(self) -> dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "span_id": self.span_id,
            "parent_span_id": self.parent_span_id,
            "name": self.name,
            "status": self.status,
            "duration_ms": self.duration_ms,
            "attributes": dict(self.attributes),
        }


class InMemorySpanExporter:
    """Bounded ring buffer capturing recent trace spans without unbounded growth."""

    def __init__(self, *, max_spans: int = 200) -> None:
        self._spans: deque[TraceSpan] = deque(maxlen=max(10, max_spans))

    def record(self, span: TraceSpan) -> None:
        self._spans.append(span)

    def recent_spans(self, *, limit: int = 50, trace_id: str | None = None) -> list[TraceSpan]:
        items = list(self._spans)
        if trace_id is not None:
            items = [s for s in items if s.trace_id == trace_id]
        return items[-max(1, limit) :]

    def clear(self) -> None:
        self._spans.clear()


_DEFAULT_EXPORTER = InMemorySpanExporter()


def get_default_span_exporter() -> InMemorySpanExporter:
    return _DEFAULT_EXPORTER


@contextmanager
def start_span(
    name: str,
    *,
    attributes: dict[str, str | int | float | bool] | None = None,
    trace_id: str | None = None,
    parent_span_id: str | None = None,
    enabled: bool = True,
    exporter: InMemorySpanExporter | None = _DEFAULT_EXPORTER,
) -> Iterator[TraceSpan]:
    """Bind nested trace_id/span_id contextvars for sync or async operations."""
    active_trace_id = trace_id or _TRACE_ID_CTX.get() or new_trace_id()
    active_parent = parent_span_id if parent_span_id is not None else _SPAN_ID_CTX.get()
    active_span_id = new_span_id()

    safe_attrs: dict[str, str | int | float | bool] = {}
    if attributes:
        for k, v in list(attributes.items())[:20]:
            safe_attrs[str(k)[:48]] = v[:120] if isinstance(v, str) else v

    span = TraceSpan(
        trace_id=active_trace_id,
        span_id=active_span_id,
        parent_span_id=active_parent,
        name=name,
        start_perf=time.perf_counter(),
        attributes=safe_attrs,
    )
    t_tok = _TRACE_ID_CTX.set(active_trace_id)
    s_tok = _SPAN_ID_CTX.set(active_span_id)
    p_tok = _PARENT_SPAN_ID_CTX.set(active_parent)
    try:
        yield span
    except Exception as exc:
        span.status = "ERROR"
        span.set_attribute("error.type", type(exc).__name__)
        raise
    finally:
        span.end_perf = time.perf_counter()
        span.duration_ms = round((span.end_perf - span.start_perf) * 1000.0, 2)
        if enabled and exporter is not None:
            exporter.record(span)
        _TRACE_ID_CTX.reset(t_tok)
        _SPAN_ID_CTX.reset(s_tok)
        _PARENT_SPAN_ID_CTX.reset(p_tok)
