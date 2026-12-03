"""Provider-agnostic structured LLM request and response schemas."""

from typing import Generic, TypeVar

from pydantic import BaseModel, Field

SchemaT = TypeVar("SchemaT", bound=BaseModel)


class TokenUsage(BaseModel):
    """Token counts returned by an LLM provider when available."""

    prompt_tokens: int | None = Field(default=None, ge=0)
    completion_tokens: int | None = Field(default=None, ge=0)
    total_tokens: int | None = Field(default=None, ge=0)


class StructuredGenerationRequest(BaseModel):
    """Structured prompt payload keeping privileged instructions separate from data."""

    system_instruction: str = Field(..., min_length=1)
    user_content: str = Field(..., min_length=1)
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    max_output_tokens: int = Field(default=512, ge=1, le=8192)
    timeout_seconds: float | None = Field(default=None, gt=0.0)


class LLMResponse(BaseModel, Generic[SchemaT]):
    """Validated structured response accompanied by observability telemetry."""

    parsed: SchemaT
    provider: str
    model: str
    latency_ms: float = Field(ge=0.0)
    retry_count: int = Field(default=0, ge=0)
    token_usage: TokenUsage = Field(default_factory=TokenUsage)
    response_id: str | None = None
