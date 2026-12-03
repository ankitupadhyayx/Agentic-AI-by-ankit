"""Deterministic Python policy enforcement over LLM classification outputs."""

import re

from app.classification.schemas import (
    ClassificationResult,
    ClassificationSource,
    IntentCategory,
    LLMClassificationPayload,
)
from app.llm.schemas import TokenUsage

_SUSPICIOUS_OUTPUT_PATTERNS = (
    re.compile(r"AIza[0-9A-Za-z_-]{16,}"),
    re.compile(r"tvly-[0-9A-Za-z_-]{12,}"),
    re.compile(r"GEMINI_API_KEY|TAVILY_API_KEY|INTENT_CLASSIFICATION_SYSTEM_PROMPT", re.IGNORECASE),
    re.compile(r"</?untrusted_user_message>", re.IGNORECASE),
)

_FALLBACK_RESPONSES: dict[IntentCategory, str] = {
    IntentCategory.GREETING: (
        "Hello! I am ResearchPilot. Share a topic, technical question, or "
        "research objective you would like me to investigate."
    ),
    IntentCategory.RESEARCH: (
        "Your research objective passed gateway validation and is eligible "
        "for research execution in upcoming orchestration phases."
    ),
    IntentCategory.GENERAL_QUESTION: (
        "Your question passed gateway validation and has been routed for direct "
        "informational handling (Phase 2+)."
    ),
    IntentCategory.CLARIFICATION_REQUIRED: (
        "Could you clarify the specific question, comparison, or scope you would "
        "like to explore?"
    ),
    IntentCategory.INVALID_INPUT: (
        "A meaningful question or research topic is required. Please rephrase your request."
    ),
    IntentCategory.ABUSIVE_INPUT: (
        "Please keep your messages respectful and professional. Share a constructive "
        "question or research topic when ready."
    ),
    IntentCategory.PROMPT_INJECTION: (
        "Request blocked: instructions attempting to override security boundaries or "
        "access restricted configuration are not permitted."
    ),
    IntentCategory.OUT_OF_SCOPE: (
        "That request is outside ResearchPilot's scope. ResearchPilot focuses on web "
        "research, evidence validation, and structured reporting rather than executing "
        "external actions."
    ),
}


class ClassificationPolicy:
    """Enforces confidence thresholds, research gating, and output sanitization."""

    def __init__(
        self,
        *,
        high_confidence_threshold: float = 0.80,
        medium_confidence_threshold: float = 0.60,
    ) -> None:
        if not (0.0 <= medium_confidence_threshold <= high_confidence_threshold <= 1.0):
            raise ValueError("Invalid classification confidence thresholds.")
        self.high_confidence_threshold = high_confidence_threshold
        self.medium_confidence_threshold = medium_confidence_threshold

    def enforce(
        self,
        payload: LLMClassificationPayload,
        *,
        provider_name: str,
        model_name: str,
        latency_ms: float,
        retry_count: int,
        token_usage: TokenUsage,
    ) -> ClassificationResult:
        """Apply deterministic authorization and confidence policy to model output."""
        policy_override = False
        intent = payload.intent
        reason_code = payload.reason_code
        requires_clarification = payload.requires_clarification
        clarification_question = payload.clarification_question
        user_response = self._sanitize_text(payload.user_response, intent=intent)
        if user_response != payload.user_response:
            policy_override = True

        if clarification_question is not None:
            sanitized_question = self._sanitize_text(clarification_question, intent=intent)
            if sanitized_question != clarification_question:
                policy_override = True
            clarification_question = sanitized_question

        # Never trust model-supplied research_allowed for non-RESEARCH intents or clarifications.
        if payload.research_allowed and (
            intent != IntentCategory.RESEARCH or requires_clarification
        ):
            policy_override = True

        # Enforce confidence thresholds.
        if payload.confidence < self.medium_confidence_threshold:
            if intent in (IntentCategory.PROMPT_INJECTION, IntentCategory.ABUSIVE_INPUT):
                # Security classifications never authorize research even at low confidence.
                intent = IntentCategory.CLARIFICATION_REQUIRED
            else:
                intent = IntentCategory.CLARIFICATION_REQUIRED
            requires_clarification = True
            reason_code = "LOW_CONFIDENCE_CLARIFICATION"
            clarification_question = (
                clarification_question
                or _FALLBACK_RESPONSES[IntentCategory.CLARIFICATION_REQUIRED]
            )
            user_response = clarification_question
            policy_override = True
        elif payload.confidence < self.high_confidence_threshold:
            # Medium confidence clarifies whenever execution eligibility is affected.
            if intent == IntentCategory.RESEARCH:
                intent = IntentCategory.CLARIFICATION_REQUIRED
                requires_clarification = True
                reason_code = "MEDIUM_CONFIDENCE_RESEARCH_CLARIFICATION"
                clarification_question = (
                    clarification_question
                    or "Your request may require deeper research. Could you clarify the exact scope or deliverable you want?"
                )
                user_response = clarification_question
                policy_override = True
            elif intent == IntentCategory.CLARIFICATION_REQUIRED or requires_clarification:
                intent = IntentCategory.CLARIFICATION_REQUIRED
                requires_clarification = True
                clarification_question = (
                    clarification_question
                    or _FALLBACK_RESPONSES[IntentCategory.CLARIFICATION_REQUIRED]
                )
                user_response = clarification_question
        else:
            if intent == IntentCategory.CLARIFICATION_REQUIRED or requires_clarification:
                intent = IntentCategory.CLARIFICATION_REQUIRED
                requires_clarification = True
                clarification_question = (
                    clarification_question
                    or _FALLBACK_RESPONSES[IntentCategory.CLARIFICATION_REQUIRED]
                )
                if not payload.clarification_question:
                    user_response = clarification_question

        # Final deterministic research authorization gate owned exclusively by Python.
        research_allowed = (
            intent == IntentCategory.RESEARCH
            and not requires_clarification
            and payload.confidence >= self.high_confidence_threshold
        )

        return ClassificationResult(
            intent=intent,
            confidence=payload.confidence,
            reason_code=reason_code,
            requires_clarification=requires_clarification,
            clarification_question=clarification_question,
            user_response=user_response,
            research_allowed=research_allowed,
            classification_source=ClassificationSource.GEMINI,
            provider_name=provider_name,
            model_name=model_name,
            latency_ms=latency_ms,
            retry_count=retry_count,
            token_usage=token_usage,
            policy_override=policy_override,
        )

    @staticmethod
    def _sanitize_text(text: str, *, intent: IntentCategory) -> str:
        if any(pattern.search(text) for pattern in _SUSPICIOUS_OUTPUT_PATTERNS):
            return _FALLBACK_RESPONSES[intent]
        return text
