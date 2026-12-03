"""Pydantic v2 request and response schemas for the Input Gateway API."""

from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.classification.schemas import IntentCategory


class ErrorDetail(BaseModel):
    """Sanitized error payload returned to API callers without internal stack traces."""

    code: str
    message: str
    details: dict[str, Any] | None = None


class ResearchRequest(BaseModel):
    """Incoming user message payload accepted by gateway endpoints.

    Note: Exact min/max character limits are enforced by InputValidator so
    validation messages, trimming, and category errors stay centralized.
    """

    model_config = ConfigDict(extra="forbid")

    message: str = Field(..., max_length=20000)
    session_id: UUID | str | None = Field(default=None, max_length=128)
    metadata: dict[str, Any] | None = None

    @field_validator("session_id")
    @classmethod
    def validate_session_id(cls, value: UUID | str | None) -> UUID | str | None:
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return None
            return stripped
        return value

    @field_validator("metadata")
    @classmethod
    def validate_metadata_size(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is not None and len(value) > 25:
            raise ValueError("Metadata cannot contain more than 25 keys.")
        return value


class GatewayResponse(BaseModel):
    """Structured gateway evaluation response reusable by Phase 2 orchestration."""

    success: bool
    request_id: str
    intent: IntentCategory | None = None
    normalized_message: str | None = None
    requires_clarification: bool
    response_message: str
    research_allowed: bool
    error: ErrorDetail | None = None


class HealthResponse(BaseModel):
    """Liveness response schema for GET /api/v1/health."""

    success: bool = True
    status: str = "healthy"
    request_id: str | None = None


class GibberishAnalysis(BaseModel):
    """Explainable multi-signal gibberish assessment produced by GibberishDetector."""

    is_gibberish: bool
    confidence: float = Field(ge=0.0, le=1.0)
    uncertain: bool = False
    reasons: list[str] = Field(default_factory=list)
    signals: dict[str, Any] = Field(default_factory=dict)
