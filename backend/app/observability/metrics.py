"""Lightweight extensible metrics abstraction for API, orchestration, tools, LLM, and Phase 5 observability."""

from abc import ABC, abstractmethod
from threading import Lock

from pydantic import BaseModel, Field


class MetricsSnapshot(BaseModel):
    """Point-in-time counters and latency metrics without high-cardinality labels."""

    total_classifications: int = Field(default=0, ge=0)
    gemini_calls: int = Field(default=0, ge=0)
    fast_path_classifications: int = Field(default=0, ge=0)
    provider_errors: int = Field(default=0, ge=0)
    total_latency_ms: float = Field(default=0.0, ge=0.0)
    average_latency_ms: float = Field(default=0.0, ge=0.0)
    total_retries: int = Field(default=0, ge=0)
    low_confidence_classifications: int = Field(default=0, ge=0)

    # Phase 5 Evidence & Reporting Metrics
    evidence_passages_collected: int = Field(default=0, ge=0)
    evidence_duplicates_removed: int = Field(default=0, ge=0)
    evidence_collection_total_ms: float = Field(default=0.0, ge=0.0)
    claims_extracted: int = Field(default=0, ge=0)
    claims_mapped: int = Field(default=0, ge=0)
    unsupported_claims: int = Field(default=0, ge=0)
    citation_validation_failures: int = Field(default=0, ge=0)
    potential_conflicts_detected: int = Field(default=0, ge=0)
    unresolved_conflicts: int = Field(default=0, ge=0)
    reports_generated: int = Field(default=0, ge=0)
    report_validation_failures: int = Field(default=0, ge=0)
    report_synthesis_total_ms: float = Field(default=0.0, ge=0.0)
    report_repair_retries: int = Field(default=0, ge=0)

    # Phase 6 API, Orchestration, Recovery, Idempotency, Tool & LLM Metrics
    http_requests_total: int = Field(default=0, ge=0)
    http_requests_by_status_group: dict[str, int] = Field(default_factory=dict)
    http_request_total_ms: float = Field(default=0.0, ge=0.0)
    rate_limit_exceeded_total: int = Field(default=0, ge=0)
    rate_limit_exceeded_by_bucket: dict[str, int] = Field(default_factory=dict)
    executions_completed: int = Field(default=0, ge=0)
    executions_partial: int = Field(default=0, ge=0)
    executions_failed: int = Field(default=0, ge=0)
    executions_cancelled: int = Field(default=0, ge=0)
    executions_resumed: int = Field(default=0, ge=0)
    execution_total_duration_ms: float = Field(default=0.0, ge=0.0)
    recovery_outcomes: dict[str, int] = Field(default_factory=dict)
    idempotency_replays: int = Field(default=0, ge=0)
    idempotency_conflicts: int = Field(default=0, ge=0)
    tool_calls_total: int = Field(default=0, ge=0)
    tool_calls_failed: int = Field(default=0, ge=0)
    tool_calls_by_name: dict[str, int] = Field(default_factory=dict)
    search_failures: int = Field(default=0, ge=0)
    extraction_failures: int = Field(default=0, ge=0)
    llm_calls_total: int = Field(default=0, ge=0)
    llm_prompt_tokens: int = Field(default=0, ge=0)
    llm_completion_tokens: int = Field(default=0, ge=0)
    llm_total_tokens: int = Field(default=0, ge=0)


class MetricsRecorder(ABC):
    """Abstract interface allowing future export to Prometheus/OpenTelemetry."""

    @abstractmethod
    def record_classification(
        self,
        *,
        source: str,
        latency_ms: float,
        retry_count: int = 0,
        low_confidence: bool = False,
    ) -> None:
        """Record a completed classification event."""

    @abstractmethod
    def record_provider_error(self, *, latency_ms: float = 0.0, retry_count: int = 0) -> None:
        """Record a failed LLM provider invocation."""

    def record_evidence_collection(
        self,
        *,
        collected_count: int,
        duplicates_removed: int,
        duration_ms: float,
    ) -> None:
        """Record evidence collection counts and latency."""

    def record_claims_and_validation(
        self,
        *,
        claims_extracted: int,
        claims_mapped: int,
        unsupported_claims: int,
        citation_failures: int,
        conflicts_detected: int,
        unresolved_conflicts: int,
    ) -> None:
        """Record claim mapping, citation validation, and conflict metrics."""

    def record_report_synthesis(
        self,
        *,
        duration_ms: float,
        validation_failed: bool,
        repair_retries: int = 0,
    ) -> None:
        """Record report synthesis and bounded repair telemetry."""

    def record_http_request(self, *, status_code: int, duration_ms: float) -> None:
        """Record HTTP response status group and duration without path/ID cardinality."""

    def record_rate_limit_exceeded(self, *, bucket: str = "default") -> None:
        """Record a rate limit rejection for a bounded quota bucket."""

    def record_execution_outcome(
        self,
        *,
        status: str,
        duration_ms: float | None = None,
        recovery_resumed: bool = False,
    ) -> None:
        """Record terminal execution status and wall-clock duration."""

    def record_recovery_outcome(self, outcome: str) -> None:
        """Record recovery disposition category."""

    def record_idempotency_outcome(self, outcome: str) -> None:
        """Record idempotency replay or conflict events."""

    def record_tool_execution(
        self,
        *,
        tool_name: str,
        succeeded: bool,
    ) -> None:
        """Record bounded per-tool execution counts and failures."""

    def record_search_failure(self, *, count: int = 1) -> None:
        """Record web search provider failures."""

    def record_extraction_failure(self, *, count: int = 1) -> None:
        """Record web content extraction failures."""

    def record_llm_call(
        self,
        *,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        total_tokens: int = 0,
    ) -> None:
        """Record LLM request and token counters."""

    @abstractmethod
    def snapshot(self) -> MetricsSnapshot:
        """Return a thread-safe snapshot of recorded counters."""

    @abstractmethod
    def reset(self) -> None:
        """Clear recorded counters (primarily for isolated tests)."""


class InMemoryMetricsRecorder(MetricsRecorder):
    """Thread-safe in-memory observability metrics recorder."""

    def __init__(self) -> None:
        self._lock = Lock()
        self.reset()

    def record_classification(
        self,
        *,
        source: str,
        latency_ms: float,
        retry_count: int = 0,
        low_confidence: bool = False,
    ) -> None:
        with self._lock:
            self._total_classifications += 1
            if source == "GEMINI":
                self._gemini_calls += 1
            else:
                self._fast_path_classifications += 1
            self._total_latency_ms += max(0.0, latency_ms)
            self._total_retries += max(0, retry_count)
            if low_confidence:
                self._low_confidence_classifications += 1

    def record_provider_error(self, *, latency_ms: float = 0.0, retry_count: int = 0) -> None:
        with self._lock:
            self._provider_errors += 1
            self._total_latency_ms += max(0.0, latency_ms)
            self._total_retries += max(0, retry_count)

    def record_evidence_collection(
        self,
        *,
        collected_count: int,
        duplicates_removed: int,
        duration_ms: float,
    ) -> None:
        with self._lock:
            self._evidence_passages_collected += max(0, collected_count)
            self._evidence_duplicates_removed += max(0, duplicates_removed)
            self._evidence_collection_total_ms += max(0.0, duration_ms)

    def record_claims_and_validation(
        self,
        *,
        claims_extracted: int,
        claims_mapped: int,
        unsupported_claims: int,
        citation_failures: int,
        conflicts_detected: int,
        unresolved_conflicts: int,
    ) -> None:
        with self._lock:
            self._claims_extracted += max(0, claims_extracted)
            self._claims_mapped += max(0, claims_mapped)
            self._unsupported_claims += max(0, unsupported_claims)
            self._citation_validation_failures += max(0, citation_failures)
            self._potential_conflicts_detected += max(0, conflicts_detected)
            self._unresolved_conflicts += max(0, unresolved_conflicts)

    def record_report_synthesis(
        self,
        *,
        duration_ms: float,
        validation_failed: bool,
        repair_retries: int = 0,
    ) -> None:
        with self._lock:
            self._reports_generated += 1
            if validation_failed:
                self._report_validation_failures += 1
            self._report_synthesis_total_ms += max(0.0, duration_ms)
            self._report_repair_retries += max(0, repair_retries)
            self._total_retries += max(0, repair_retries)

    def record_http_request(self, *, status_code: int, duration_ms: float) -> None:
        group = f"{max(1, status_code // 100)}xx"
        with self._lock:
            self._http_requests_total += 1
            self._http_requests_by_status_group[group] = (
                self._http_requests_by_status_group.get(group, 0) + 1
            )
            self._http_request_total_ms += max(0.0, duration_ms)

    def record_rate_limit_exceeded(self, *, bucket: str = "default") -> None:
        safe_bucket = bucket if bucket in {"default", "research_create", "report_generate", "auth"} else "other"
        with self._lock:
            self._rate_limit_exceeded_total += 1
            self._rate_limit_exceeded_by_bucket[safe_bucket] = (
                self._rate_limit_exceeded_by_bucket.get(safe_bucket, 0) + 1
            )

    def record_execution_outcome(
        self,
        *,
        status: str,
        duration_ms: float | None = None,
        recovery_resumed: bool = False,
    ) -> None:
        with self._lock:
            if status == "COMPLETED":
                self._executions_completed += 1
            elif status == "PARTIAL":
                self._executions_partial += 1
            elif status == "FAILED":
                self._executions_failed += 1
            elif status == "CANCELLED":
                self._executions_cancelled += 1
            if recovery_resumed:
                self._executions_resumed += 1
            if duration_ms is not None:
                self._execution_total_duration_ms += max(0.0, duration_ms)

    def record_recovery_outcome(self, outcome: str) -> None:
        allowed = {"resumed", "cancelled", "expired", "limit_exceeded", "non_retryable", "failed"}
        safe_key = outcome if outcome in allowed else "other"
        with self._lock:
            self._recovery_outcomes[safe_bucket := safe_key] = (
                self._recovery_outcomes.get(safe_bucket, 0) + 1
            )

    def record_idempotency_outcome(self, outcome: str) -> None:
        with self._lock:
            if outcome == "replay":
                self._idempotency_replays += 1
            elif outcome in {"conflict", "in_progress"}:
                self._idempotency_conflicts += 1

    def record_tool_execution(self, *, tool_name: str, succeeded: bool) -> None:
        allowed_tools = {"web_search", "content_extract", "calculator", "probe"}
        safe_tool = tool_name if tool_name in allowed_tools else "other"
        with self._lock:
            self._tool_calls_total += 1
            self._tool_calls_by_name[safe_tool] = self._tool_calls_by_name.get(safe_tool, 0) + 1
            if not succeeded:
                self._tool_calls_failed += 1
                if safe_tool == "web_search":
                    self._search_failures += 1
                elif safe_tool == "content_extract":
                    self._extraction_failures += 1

    def record_search_failure(self, *, count: int = 1) -> None:
        with self._lock:
            self._search_failures += max(0, count)

    def record_extraction_failure(self, *, count: int = 1) -> None:
        with self._lock:
            self._extraction_failures += max(0, count)

    def record_llm_call(
        self,
        *,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        total_tokens: int = 0,
    ) -> None:
        with self._lock:
            self._llm_calls_total += 1
            self._llm_prompt_tokens += max(0, prompt_tokens)
            self._llm_completion_tokens += max(0, completion_tokens)
            resolved_total = (
                total_tokens
                if total_tokens > 0
                else max(0, prompt_tokens) + max(0, completion_tokens)
            )
            self._llm_total_tokens += resolved_total

    def snapshot(self) -> MetricsSnapshot:
        with self._lock:
            avg = (
                round(self._total_latency_ms / self._total_classifications, 2)
                if self._total_classifications > 0
                else 0.0
            )
            return MetricsSnapshot(
                total_classifications=self._total_classifications,
                gemini_calls=self._gemini_calls,
                fast_path_classifications=self._fast_path_classifications,
                provider_errors=self._provider_errors,
                total_latency_ms=round(self._total_latency_ms, 2),
                average_latency_ms=avg,
                total_retries=self._total_retries,
                low_confidence_classifications=self._low_confidence_classifications,
                evidence_passages_collected=self._evidence_passages_collected,
                evidence_duplicates_removed=self._evidence_duplicates_removed,
                evidence_collection_total_ms=round(self._evidence_collection_total_ms, 2),
                claims_extracted=self._claims_extracted,
                claims_mapped=self._claims_mapped,
                unsupported_claims=self._unsupported_claims,
                citation_validation_failures=self._citation_validation_failures,
                potential_conflicts_detected=self._potential_conflicts_detected,
                unresolved_conflicts=self._unresolved_conflicts,
                reports_generated=self._reports_generated,
                report_validation_failures=self._report_validation_failures,
                report_synthesis_total_ms=round(self._report_synthesis_total_ms, 2),
                report_repair_retries=self._report_repair_retries,
                http_requests_total=self._http_requests_total,
                http_requests_by_status_group=dict(self._http_requests_by_status_group),
                http_request_total_ms=round(self._http_request_total_ms, 2),
                rate_limit_exceeded_total=self._rate_limit_exceeded_total,
                rate_limit_exceeded_by_bucket=dict(self._rate_limit_exceeded_by_bucket),
                executions_completed=self._executions_completed,
                executions_partial=self._executions_partial,
                executions_failed=self._executions_failed,
                executions_cancelled=self._executions_cancelled,
                executions_resumed=self._executions_resumed,
                execution_total_duration_ms=round(self._execution_total_duration_ms, 2),
                recovery_outcomes=dict(self._recovery_outcomes),
                idempotency_replays=self._idempotency_replays,
                idempotency_conflicts=self._idempotency_conflicts,
                tool_calls_total=self._tool_calls_total,
                tool_calls_failed=self._tool_calls_failed,
                tool_calls_by_name=dict(self._tool_calls_by_name),
                search_failures=self._search_failures,
                extraction_failures=self._extraction_failures,
                llm_calls_total=self._llm_calls_total,
                llm_prompt_tokens=self._llm_prompt_tokens,
                llm_completion_tokens=self._llm_completion_tokens,
                llm_total_tokens=self._llm_total_tokens,
            )

    def reset(self) -> None:
        with self._lock:
            self._total_classifications = 0
            self._gemini_calls = 0
            self._fast_path_classifications = 0
            self._provider_errors = 0
            self._total_latency_ms = 0.0
            self._total_retries = 0
            self._low_confidence_classifications = 0
            self._evidence_passages_collected = 0
            self._evidence_duplicates_removed = 0
            self._evidence_collection_total_ms = 0.0
            self._claims_extracted = 0
            self._claims_mapped = 0
            self._unsupported_claims = 0
            self._citation_validation_failures = 0
            self._potential_conflicts_detected = 0
            self._unresolved_conflicts = 0
            self._reports_generated = 0
            self._report_validation_failures = 0
            self._report_synthesis_total_ms = 0.0
            self._report_repair_retries = 0
            self._http_requests_total = 0
            self._http_requests_by_status_group = {}
            self._http_request_total_ms = 0.0
            self._rate_limit_exceeded_total = 0
            self._rate_limit_exceeded_by_bucket = {}
            self._executions_completed = 0
            self._executions_partial = 0
            self._executions_failed = 0
            self._executions_cancelled = 0
            self._executions_resumed = 0
            self._execution_total_duration_ms = 0.0
            self._recovery_outcomes = {}
            self._idempotency_replays = 0
            self._idempotency_conflicts = 0
            self._tool_calls_total = 0
            self._tool_calls_failed = 0
            self._tool_calls_by_name = {}
            self._search_failures = 0
            self._extraction_failures = 0
            self._llm_calls_total = 0
            self._llm_prompt_tokens = 0
            self._llm_completion_tokens = 0
            self._llm_total_tokens = 0
