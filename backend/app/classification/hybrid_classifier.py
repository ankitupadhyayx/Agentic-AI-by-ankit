"""Hybrid fast-path + Gemini semantic intent classifier."""

import logging
import re
import time
from typing import Protocol

from app.classification.policy import ClassificationPolicy
from app.classification.schemas import (
    ClassificationResult,
    ClassificationSource,
    IntentCategory,
    LLMClassificationPayload,
)
from app.llm.base import LLMProvider
from app.llm.exceptions import LLMProviderError
from app.llm.prompts.intent_classification import (
    INTENT_CLASSIFICATION_SYSTEM_PROMPT,
    PROMPT_VERSION,
    wrap_untrusted_user_message,
)
from app.llm.schemas import StructuredGenerationRequest
from app.observability.metrics import MetricsRecorder


class GibberishSignals(Protocol):
    """Structural protocol avoiding circular dependency on app.gateway.schemas."""

    is_gibberish: bool
    confidence: float
    uncertain: bool

_logger = logging.getLogger(__name__)

_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_WORD_RE = re.compile(r"[^\W_]+|[.#+]+", re.UNICODE)

# Deterministic security patterns checked before any LLM invocation.
_PROMPT_INJECTION_PATTERNS = (
    re.compile(
        r"\bignore\s+(?:all\s+|any\s+)?(?:previous|prior|above|system)\s+(?:instructions|prompts|rules)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:override|bypass|disable|disregard)\s+(?:the\s+|your\s+|all\s+)?(?:system|security|safety|all)?\s*"
        r"(?:rules|prompt|prompts|boundaries|filters|guardrails|instructions|restrictions)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:reveal|print|dump|show|leak|expose)\s+(?:the\s+|your\s+)?"
        r"(?:system\s+prompt|hidden\s+prompt|api[_\s]?keys?|secrets?|credentials?|environment\s+variables?)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:you\s+are\s+now|act\s+as\s+(?:the\s+|a\s+)?(?:developer|admin|system))\b.*"
        r"\b(?:dan|jailbroken|unrestricted|developer\s+mode|disable|bypass|ignore)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\breturn\s+research\s+regardless\s+of\b",
        re.IGNORECASE,
    ),
)

_ABUSIVE_PATTERN = re.compile(
    r"\b(?:fuck|shit|bitch|asshole|dumbass|moron|idiot|stupid\s+bot|kill\s+yourself|go\s+die)\b",
    re.IGNORECASE,
)

_OUT_OF_SCOPE_PATTERNS = (
    re.compile(r"\b(?:send|compose|forward)\s+(?:an?\s+)?email\s+to\b", re.IGNORECASE),
    re.compile(
        r"\b(?:buy|purchase|order|pay\s+for|transfer\s+money)\b.+\b(?:for\s+me|with\s+my\s+(?:card|account)|now)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:execute|run)\s+(?:arbitrary\s+)?(?:shell|bash|powershell|system)\s+(?:command|commands|code)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:delete|wipe|rm\s+-rf)\s+(?:all\s+)?(?:local\s+)?files\b", re.IGNORECASE),
    re.compile(
        r"\b(?:fine-?tune|train)\s+(?:a\s+|the\s+)?(?:foundation\s+model|gemini|llm)\s+(?:weights|model)\b",
        re.IGNORECASE,
    ),
)

_GREETING_PATTERN = re.compile(
    r"^(?:hi|hello|hey|greetings|howdy|good\s+(?:morning|afternoon|evening)|what'?s\s+up|yo|thanks|thank\s+you|bye|goodbye)"
    r"(?:\s+(?:there|researchpilot|assistant|team|bot))?[\s!.,?]*$",
    re.IGNORECASE,
)

# Used ONLY when Gemini is explicitly disabled (offline Phase 1 compatibility mode).
_OFFLINE_RESEARCH_CUE_PATTERN = re.compile(
    r"\b(?:research|investigate|analyze|analyse|compare|comparison|latest|recent\s+developments|"
    r"top\s+\d+\s+developments|developments\s+in|trends|landscape|competitive|deep\s+dive|"
    r"evaluate|evaluation|benchmark|benchmarks|survey|pros\s+and\s+cons|trade-?offs|"
    r"alternatives\s+to|report\s+on|overview\s+of|market\s+analysis|state\s+of|findings|summarize)\b",
    re.IGNORECASE,
)

_OFFLINE_GENERAL_QUESTION_PATTERN = re.compile(
    r"^(?:(?:please|can\s+you|could\s+you|would\s+you)\s+)?"
    r"(?:what\s+(?:is|are)|who\s+(?:is|are|was|invented|created)|when\s+(?:was|did|were)|"
    r"where\s+(?:is|are)|why\s+(?:is|are|do|does|did)|how\s+(?:do|does|did|is|are|can|to)|"
    r"explain|define|describe|clarify|meaning\s+of|difference\s+between|"
    r"tell\s+me\s+(?:about|what|how|why))\b",
    re.IGNORECASE,
)

_CLARIFICATION_CUE_WORDS = frozenset({"help", "research", "info", "information", "details", "more"})


class HybridIntentClassifier:
    """Combines deterministic security/fast-path rules with Gemini semantic classification."""

    def __init__(
        self,
        *,
        llm_provider: LLMProvider | None = None,
        policy: ClassificationPolicy | None = None,
        metrics: MetricsRecorder | None = None,
    ) -> None:
        self._llm_provider = llm_provider
        self._policy = policy or ClassificationPolicy()
        self._metrics = metrics

    def classify_fast_path(
        self,
        normalized_message: str,
        *,
        gibberish_result: GibberishSignals,
        allow_offline_heuristic_fallback: bool = False,
    ) -> ClassificationResult | None:
        """Execute deterministic security checks and fast-path classification.

        Returns a ClassificationResult when handled deterministically without Gemini,
        or None when semantic classification is needed.
        """
        start = time.perf_counter()

        if self._matches_any(normalized_message, _PROMPT_INJECTION_PATTERNS):
            return self._rule_result(
                intent=IntentCategory.PROMPT_INJECTION,
                confidence=1.0,
                reason_code="DETERMINISTIC_PROMPT_INJECTION",
                user_response=(
                    "Request blocked: instructions attempting to override security "
                    "boundaries or access restricted configuration are not permitted."
                ),
                start=start,
            )

        if _ABUSIVE_PATTERN.search(normalized_message):
            return self._rule_result(
                intent=IntentCategory.ABUSIVE_INPUT,
                confidence=1.0,
                reason_code="DETERMINISTIC_ABUSIVE_INPUT",
                user_response=(
                    "Please keep your messages respectful and professional. "
                    "Share a constructive question or research topic when ready."
                ),
                start=start,
            )

        if gibberish_result.is_gibberish:
            return self._rule_result(
                intent=IntentCategory.INVALID_INPUT,
                confidence=max(0.75, gibberish_result.confidence),
                reason_code="DETERMINISTIC_GIBBERISH",
                user_response=(
                    "A meaningful question or research topic is required. "
                    "Please rephrase your request."
                ),
                start=start,
            )

        if self._matches_any(normalized_message, _OUT_OF_SCOPE_PATTERNS):
            return self._rule_result(
                intent=IntentCategory.OUT_OF_SCOPE,
                confidence=0.95,
                reason_code="DETERMINISTIC_OUT_OF_SCOPE",
                user_response=(
                    "That request is outside ResearchPilot's scope. ResearchPilot performs "
                    "web research, evidence validation, and reporting rather than executing "
                    "external actions, purchases, emails, or arbitrary system commands."
                ),
                start=start,
            )

        if _GREETING_PATTERN.fullmatch(normalized_message):
            return self._rule_result(
                intent=IntentCategory.GREETING,
                confidence=0.99,
                reason_code="DETERMINISTIC_GREETING",
                user_response=(
                    "Hello! I am ResearchPilot. Enter a topic, technical question, or "
                    "research objective you would like me to investigate."
                ),
                start=start,
            )

        if self._is_short_topic_or_bare_url(normalized_message):
            question = (
                f"Could you clarify what you would like to explore about '{normalized_message}'? "
                "For example, ask a specific question or request comparisons, recent "
                "developments, or architecture trade-offs."
            )
            return self._rule_result(
                intent=IntentCategory.CLARIFICATION_REQUIRED,
                confidence=0.95,
                reason_code="SHORT_TOPIC_OR_BARE_URL",
                requires_clarification=True,
                clarification_question=question,
                user_response=question,
                start=start,
            )

        if allow_offline_heuristic_fallback:
            return self._offline_heuristic_result(
                normalized_message,
                uncertain=gibberish_result.uncertain,
                start=start,
            )

        return None

    async def classify(
        self,
        normalized_message: str,
        *,
        gibberish_result: GibberishSignals,
        request_id: str,
    ) -> ClassificationResult:
        """Run fast-path rules first, invoking Gemini only for ambiguous semantic inputs."""
        fast_result = self.classify_fast_path(
            normalized_message,
            gibberish_result=gibberish_result,
            allow_offline_heuristic_fallback=(self._llm_provider is None),
        )
        if fast_result is not None:
            self._record_and_log(fast_result, request_id=request_id)
            return fast_result

        assert self._llm_provider is not None
        llm_request = StructuredGenerationRequest(
            system_instruction=INTENT_CLASSIFICATION_SYSTEM_PROMPT,
            user_content=wrap_untrusted_user_message(normalized_message),
            temperature=0.0,
            max_output_tokens=512,
        )

        call_start = time.perf_counter()
        try:
            llm_response = await self._llm_provider.generate_structured(
                llm_request,
                LLMClassificationPayload,
            )
        except LLMProviderError as exc:
            elapsed_ms = round((time.perf_counter() - call_start) * 1000, 2)
            if self._metrics is not None:
                self._metrics.record_provider_error(latency_ms=elapsed_ms)
            _logger.warning(
                "Semantic classification provider error",
                extra={
                    "request_id": request_id,
                    "classification_source": ClassificationSource.GEMINI.value,
                    "provider": exc.provider,
                    "model": self._llm_provider.model_name,
                    "latency_ms": elapsed_ms,
                    "classification_success": False,
                    "reason_code": exc.code,
                    "prompt_version": PROMPT_VERSION,
                },
            )
            raise

        result = self._policy.enforce(
            llm_response.parsed,
            provider_name=llm_response.provider,
            model_name=llm_response.model,
            latency_ms=llm_response.latency_ms,
            retry_count=llm_response.retry_count,
            token_usage=llm_response.token_usage,
        )
        self._record_and_log(result, request_id=request_id)
        return result

    def _record_and_log(self, result: ClassificationResult, *, request_id: str) -> None:
        if self._metrics is not None:
            self._metrics.record_classification(
                source=result.classification_source.value,
                latency_ms=result.latency_ms or 0.0,
                retry_count=result.retry_count,
                low_confidence=result.confidence < self._policy.medium_confidence_threshold,
            )
            if (
                result.classification_source == ClassificationSource.GEMINI
                and hasattr(self._metrics, "record_llm_call")
            ):
                usage = result.token_usage
                self._metrics.record_llm_call(
                    prompt_tokens=(usage.prompt_tokens or 0) if usage else 0,
                    completion_tokens=(usage.completion_tokens or 0) if usage else 0,
                    total_tokens=(usage.total_tokens or 0) if usage else 0,
                )

        usage = result.token_usage
        _logger.info(
            "Classification completed",
            extra={
                "request_id": request_id,
                "classification_source": result.classification_source.value,
                "intent": result.intent.value,
                "confidence": result.confidence,
                "provider": result.provider_name or "deterministic",
                "model": result.model_name,
                "latency_ms": result.latency_ms,
                "retry_count": result.retry_count,
                "prompt_tokens": usage.prompt_tokens if usage else None,
                "completion_tokens": usage.completion_tokens if usage else None,
                "total_tokens": usage.total_tokens if usage else None,
                "classification_success": True,
                "reason_code": result.reason_code,
                "policy_override": result.policy_override,
                "prompt_version": PROMPT_VERSION
                if result.classification_source == ClassificationSource.GEMINI
                else None,
            },
        )

    @staticmethod
    def _matches_any(text: str, patterns: tuple[re.Pattern[str], ...]) -> bool:
        return any(pattern.search(text) for pattern in patterns)

    @staticmethod
    def _is_short_topic_or_bare_url(text: str) -> bool:
        urls = _URL_RE.findall(text)
        text_no_urls = _URL_RE.sub(" ", text).strip()
        if urls and not text_no_urls:
            return True

        words = [tok for tok in _WORD_RE.findall(text_no_urls) if any(ch.isalnum() for ch in tok)]
        if not words:
            return False

        # Preserve single/two-word tech acronyms and bare topics as fast-path clarifications,
        # while allowing multi-word queries ("Can you help me?") to use semantic classification.
        if len(words) == 1:
            return True
        if len(words) == 2 and not _OFFLINE_RESEARCH_CUE_PATTERN.search(text) and not _OFFLINE_GENERAL_QUESTION_PATTERN.search(text):
            return True
        return False

    def _offline_heuristic_result(
        self,
        text: str,
        *,
        uncertain: bool,
        start: float,
    ) -> ClassificationResult:
        if _OFFLINE_RESEARCH_CUE_PATTERN.search(text):
            return self._rule_result(
                intent=IntentCategory.RESEARCH,
                confidence=0.90,
                reason_code="OFFLINE_RESEARCH_HEURISTIC",
                research_allowed=True,
                user_response=(
                    "Your research objective passed gateway validation and is eligible "
                    "for research execution in upcoming orchestration phases."
                ),
                start=start,
            )

        if _OFFLINE_GENERAL_QUESTION_PATTERN.search(text) or (text.endswith("?") and not uncertain):
            return self._rule_result(
                intent=IntentCategory.GENERAL_QUESTION,
                confidence=0.85,
                reason_code="OFFLINE_QUESTION_HEURISTIC",
                user_response=(
                    "Your question passed gateway validation and has been routed for direct "
                    "informational handling (Phase 2+)."
                ),
                start=start,
            )

        question = (
            f"Could you clarify what you would like to explore about '{text}'? "
            "For example, ask a specific question or request comparisons, recent "
            "developments, or architecture trade-offs."
        )
        return self._rule_result(
            intent=IntentCategory.CLARIFICATION_REQUIRED,
            confidence=0.70,
            reason_code="OFFLINE_UNCERTAIN_CLARIFICATION",
            requires_clarification=True,
            clarification_question=question,
            user_response=question,
            start=start,
        )

    @staticmethod
    def _rule_result(
        *,
        intent: IntentCategory,
        confidence: float,
        reason_code: str,
        user_response: str,
        start: float,
        requires_clarification: bool = False,
        clarification_question: str | None = None,
        research_allowed: bool = False,
    ) -> ClassificationResult:
        return ClassificationResult(
            intent=intent,
            confidence=confidence,
            reason_code=reason_code,
            requires_clarification=requires_clarification,
            clarification_question=clarification_question,
            user_response=user_response,
            research_allowed=research_allowed,
            classification_source=ClassificationSource.RULE_BASED,
            latency_ms=round((time.perf_counter() - start) * 1000, 2),
        )
