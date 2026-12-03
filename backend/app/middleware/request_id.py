"""ASGI middleware for request ID, W3C trace context propagation, metrics, and access logging."""

import logging
import time
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.request_context import (
    reset_request_id,
    sanitize_or_create_request_id,
    set_request_id,
)
from app.observability.tracing import (
    format_traceparent,
    parse_traceparent,
    start_span,
)

_logger = logging.getLogger("app.http")


class RequestIDMiddleware:
    """Propagates X-Request-ID and trace context, records HTTP metrics, and logs requests."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        raw_request_id: str | None = None
        raw_traceparent: str | None = None
        for header_name, header_value in scope.get("headers", ()):
            lower_name = header_name.lower()
            if lower_name == b"x-request-id":
                raw_request_id = header_value.decode("latin-1")
            elif lower_name == b"traceparent":
                raw_traceparent = header_value.decode("latin-1")

        request_id = sanitize_or_create_request_id(raw_request_id)
        parsed_trace = parse_traceparent(raw_traceparent)
        incoming_trace_id = parsed_trace[0] if parsed_trace else None
        incoming_parent_span = parsed_trace[1] if parsed_trace else None

        state = scope.setdefault("state", {})
        state["request_id"] = request_id
        token = set_request_id(request_id)

        method = str(scope.get("method", ""))
        path = str(scope.get("path", ""))
        start = time.perf_counter()
        status_code = 500

        app_obj: Any = scope.get("app")
        app_state = getattr(app_obj, "state", None)
        app_settings = getattr(app_state, "settings", None)
        tracing_enabled = getattr(app_settings, "TRACING_ENABLED", True) if app_settings else True
        metrics_enabled = getattr(app_settings, "METRICS_ENABLED", True) if app_settings else True
        metrics_recorder = getattr(app_state, "metrics_recorder", None)

        with start_span(
            "http.request",
            attributes={"http.method": method, "http.path": path},
            trace_id=incoming_trace_id,
            parent_span_id=incoming_parent_span,
            enabled=bool(tracing_enabled),
        ) as span:
            state["trace_id"] = span.trace_id
            state["span_id"] = span.span_id
            traceparent_out = format_traceparent(span.trace_id, span.span_id)

            async def send_with_request_id(message: Message) -> None:
                nonlocal status_code
                if message["type"] == "http.response.start":
                    status_code = int(message["status"])
                    span.set_attribute("http.status_code", status_code)
                    headers = [
                        (k, v)
                        for k, v in message.get("headers", [])
                        if k.lower() not in {b"x-request-id", b"traceparent"}
                    ]
                    headers.append((b"x-request-id", request_id.encode("ascii")))
                    if traceparent_out is not None:
                        headers.append((b"traceparent", traceparent_out.encode("ascii")))
                    message["headers"] = headers
                await send(message)

            try:
                await self.app(scope, receive, send_with_request_id)
            finally:
                duration_ms = round((time.perf_counter() - start) * 1000, 2)
                if metrics_enabled and metrics_recorder is not None:
                    recorder = getattr(metrics_recorder, "record_http_request", None)
                    if callable(recorder):
                        recorder(status_code=status_code, duration_ms=duration_ms)
                _logger.info(
                    "HTTP request completed",
                    extra={
                        "request_id": request_id,
                        "method": method,
                        "path": path,
                        "status_code": status_code,
                        "duration_ms": duration_ms,
                    },
                )
                reset_request_id(token)
