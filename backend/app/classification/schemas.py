"""Intent classification schemas shared across Phase 1, Phase 2, and orchestration."""

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.llm.schemas import TokenUsage


class IntentCategory(str, Enum):
    """Supported user intent categories defined in project.md FR-02."""

    GREETING = "GREETING"
    RESEARCH = "RESEARCH"
    GENERAL_QUESTION = "GENERAL_QUESTION"
    CLARIFICATION_REQUIRED = "CLARIFICATION_REQUIRED"
    INVALID_INPUT = "INVALID_INPUT"
    ABUSIVE_INPUT = "ABUSIVE_INPUT"
    PROMPT_INJECTION = "PROMPT_INJECTION"
    OUT_OF_SCOPE = "OUT_OF_SCOPE"


class ClassificationSource(str, Enum):
    """Indicates whether deterministic rules or Gemini classified the message."""

    RULE_BASED = "RULE_BASED"
    GEMINI = "GEMINI"


class LLMClassificationPayload(BaseModel):
    """Strict structured output schema validated directly against Gemini JSON."""

    model_config = ConfigDict(extra="forbid")

    intent: IntentCategory
    confidence: float = Field(ge=0.0, le=1.0)
    reason_code: str = Field(
        min_length=2,
        max_length=64,
        pattern=r"^[A-Z][A-Z0-9_]*$",
    )
    requires_clarification: bool = False
    clarification_question: str | None = Field(default=None, max_length=300)
    user_response: str = Field(min_length=1, max_length=600)
    research_allowed: bool = False

    @field_validator("user_response")
    @classmethod
    def validate_user_response_non_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("user_response must not be blank.")
        return cleaned

    @field_validator("clarification_question")
    @classmethod
    def normalize_clarification_question(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class ClassificationResult(BaseModel):
    """Authoritative internal classification verdict after Python policy enforcement."""

    model_config = ConfigDict(extra="forbid")

    intent: IntentCategory
    confidence: float = Field(ge=0.0, le=1.0)
    reason_code: str = Field(min_length=2, max_length=64)
    requires_clarification: bool
    clarification_question: str | None = None
    user_response: str = Field(min_length=1)
    research_allowed: bool
    classification_source: ClassificationSource
    provider_name: str | None = None
    model_name: str | None = None
    latency_ms: float | None = Field(default=None, ge=0.0)
    retry_count: int = Field(default=0, ge=0)
    token_usage: TokenUsage | None = None
    policy_override: bool = False

    @model_validator(mode="after")
    def enforce_structural_invariants(self) -> "ClassificationResult":
        if self.intent != IntentCategory.RESEARCH and self.research_allowed:
            raise ValueError("research_allowed cannot be True for non-RESEARCH intents.")
        if self.requires_clarification and self.research_allowed:
            raise ValueError("research_allowed cannot be True when clarification is required.")
        if self.intent == IntentCategory.CLARIFICATION_REQUIRED and not self.requires_clarification:
            raise ValueError(
                "requires_clarification must be True when intent is CLARIFICATION_REQUIRED."
            )
        return self
