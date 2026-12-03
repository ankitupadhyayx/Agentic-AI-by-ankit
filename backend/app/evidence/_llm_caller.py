"""Shared bounded LLM invocation helper reusing Phase 2 LLMProvider safely."""

import asyncio
from typing import TypeVar

from pydantic import BaseModel

from app.evidence.exceptions import EvidenceProcessingError
from app.llm.base import LLMProvider
from app.llm.exceptions import LLMConfigurationError, LLMProviderError
from app.llm.schemas import LLMResponse, StructuredGenerationRequest
from app.observability.metrics import MetricsRecorder

SchemaT = TypeVar("SchemaT", bound=BaseModel)


async def generate_structured_bounded(
    *,
    llm_provider: LLMProvider | None,
    request: StructuredGenerationRequest,
    response_schema: type[SchemaT],
    max_retries: int = 1,
    retry_backoff_seconds: float = 0.25,
    metrics: MetricsRecorder | None = None,
    stage_label: str = "evidence_processing",
) -> LLMResponse[SchemaT]:
    """Invoke shared LLMProvider with bounded transient retries and metrics tracking."""
    if llm_provider is None:
        raise EvidenceProcessingError(
            f"LLM provider is disabled or unconfigured for {stage_label}.",
            code="LLM_UNAVAILABLE",
            status_code=503,
        )

    attempts = max(0, max_retries) + 1
    last_error: LLMProviderError | None = None

    for attempt in range(attempts):
        try:
            response = await llm_provider.generate_structured(request, response_schema)
            if metrics is not None and hasattr(metrics, "record_llm_call"):
                usage = response.token_usage
                metrics.record_llm_call(
                    prompt_tokens=usage.prompt_tokens or 0,
                    completion_tokens=usage.completion_tokens or 0,
                    total_tokens=usage.total_tokens or 0,
                )
            return response
        except asyncio.CancelledError:
            raise
        except LLMConfigurationError as exc:
            if metrics is not None:
                metrics.record_provider_error(latency_ms=0.0, retry_count=attempt)
            raise EvidenceProcessingError(
                exc.message,
                code=exc.code,
                status_code=503,
            ) from exc
        except LLMProviderError as exc:
            last_error = exc
            if metrics is not None:
                metrics.record_provider_error(latency_ms=0.0, retry_count=attempt)
            if not exc.retryable or attempt >= attempts - 1:
                raise EvidenceProcessingError(
                    exc.message,
                    code=exc.code,
                    status_code=exc.status_code,
                    details=exc.details,
                ) from exc
            if retry_backoff_seconds > 0:
                await asyncio.sleep(retry_backoff_seconds * (2**attempt))

    assert last_error is not None
    raise EvidenceProcessingError(
        last_error.message,
        code=last_error.code,
        status_code=last_error.status_code,
    )
