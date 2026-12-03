"""Structured JSON logging with secret redaction and request context correlation."""

from datetime import datetime, timezone
import json
import logging
import re
from typing import Any

from app.core.request_context import get_request_id
from app.observability.tracing import get_parent_span_id, get_span_id, get_trace_id

_SECRET_PATTERNS = (
    re.compile(r"(AIza[0-9A-Za-z_-]{16,})"),
    re.compile(r"(tvly-[0-9A-Za-z_-]{12,})"),
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._-]+"),
    re.compile(r"(?i)((?:api[_-]?key|token|secret|password)\s*[=:]\s*)([^\s,;'\"]+)"),
    re.compile(r"(?i)(postgres(?:ql)?(?:\+psycopg)?://[^:\s/]+:)([^@\s]+)(@)"),
)

_SAFE_EXTRA_FIELDS = (
    "method",
    "path",
    "status_code",
    "duration_ms",
    "classification_source",
    "intent",
    "confidence",
    "provider",
    "model",
    "latency_ms",
    "retry_count",
    "prompt_tokens",
    "completion_tokens",
    "total_tokens",
    "classification_success",
    "reason_code",
    "policy_override",
    "prompt_version",
    "execution_id",
    "session_id",
    "plan_id",
    "task_id",
    "tool_name",
    "execution_state",
    "task_state",
    "failure_code",
    "cancelled",
    "completed_tasks",
    "failed_tasks",
    "tool_calls",
    "attempt_number",
    "search_query_id",
    "search_result_count",
    "unique_source_count",
    "duplicate_source_count",
    "extraction_success_count",
    "extraction_failure_count",
    "unsafe_url_rejection_count",
    "ranking_duration_ms",
    "extraction_duration_ms",
    "evidence_count",
    "evidence_duplicates_removed",
    "evidence_collection_ms",
    "claim_count",
    "mapped_claim_count",
    "unsupported_claim_count",
    "citation_valid_count",
    "citation_invalid_count",
    "conflict_count",
    "unresolved_conflict_count",
    "report_id",
    "report_status",
    "report_synthesis_ms",
    "repair_attempts",
    "trace_id",
    "span_id",
    "parent_span_id",
    "operation",
    "outcome",
    "error_category",
    "rate_limit_bucket",
    "idempotency_key_hash",
    "recovery_attempts",
    "worker_id",
)


def redact_sensitive_text(text: str) -> str:
    """Scrub recognizable credential patterns before emitting log lines."""
    redacted = text
    redacted = _SECRET_PATTERNS[0].sub("[REDACTED_GOOGLE_KEY]", redacted)
    redacted = _SECRET_PATTERNS[1].sub("[REDACTED_TAVILY_KEY]", redacted)
    redacted = _SECRET_PATTERNS[2].sub(r"\1[REDACTED]", redacted)
    redacted = _SECRET_PATTERNS[3].sub(r"\1[REDACTED]", redacted)
    redacted = _SECRET_PATTERNS[4].sub(r"\1[REDACTED]\3", redacted)
    return redacted


class SensitiveDataFilter(logging.Filter):
    """Logging filter that scrubs credentials from log record messages."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_sensitive_text(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = {
                    k: redact_sensitive_text(v) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
            elif isinstance(record.args, tuple):
                record.args = tuple(
                    redact_sensitive_text(arg) if isinstance(arg, str) else arg
                    for arg in record.args
                )
        return True


class StructuredJsonFormatter(logging.Formatter):
    """Format log records as single-line JSON objects for observability."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_sensitive_text(record.getMessage()),
            "request_id": getattr(record, "request_id", None) or get_request_id(),
        }
        trace_id = getattr(record, "trace_id", None) or get_trace_id()
        span_id = getattr(record, "span_id", None) or get_span_id()
        parent_span_id = getattr(record, "parent_span_id", None) or get_parent_span_id()
        if trace_id is not None:
            payload["trace_id"] = trace_id
        if span_id is not None:
            payload["span_id"] = span_id
        if parent_span_id is not None:
            payload["parent_span_id"] = parent_span_id

        for field in _SAFE_EXTRA_FIELDS:
            if field in {"trace_id", "span_id", "parent_span_id"}:
                continue
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value

        if record.exc_info and record.exc_info[0] is not None:
            payload["exception_type"] = record.exc_info[0].__name__

        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    """Configure root application logging idempotently with JSON output and redaction."""
    root_logger = logging.getLogger()
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    root_logger.setLevel(numeric_level)

    handler = logging.StreamHandler()
    handler.setLevel(numeric_level)
    handler.setFormatter(StructuredJsonFormatter())
    handler.addFilter(SensitiveDataFilter())

    root_logger.handlers.clear()
    root_logger.addHandler(handler)
