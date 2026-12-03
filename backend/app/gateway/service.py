"""Gateway service orchestrating input validation, gibberish checks, and hybrid routing."""

from app.classification.hybrid_classifier import HybridIntentClassifier
from app.classification.schemas import ClassificationResult
from app.gateway.gibberish_detector import GibberishDetector
from app.gateway.schemas import GatewayResponse, ResearchRequest
from app.gateway.validator import InputValidator


class GatewayService:
    """Validates inputs, detects gibberish, and routes intents via HybridIntentClassifier.

    Phase 2 executes deterministic security and fast-path rules first, calling the
    configured LLMProvider only for ambiguous natural-language inputs, and never
    executes research tools.
    """

    def __init__(
        self,
        *,
        validator: InputValidator,
        gibberish_detector: GibberishDetector,
        classifier: HybridIntentClassifier | None = None,
    ) -> None:
        self.validator = validator
        self.gibberish_detector = gibberish_detector
        self._classifier = classifier or HybridIntentClassifier(llm_provider=None)

    def evaluate(self, request: ResearchRequest, *, request_id: str) -> GatewayResponse:
        """Synchronous deterministic evaluation entry point (Phase 1 compatibility)."""
        normalized = self.validator.validate(request.message)
        gibberish_result = self.gibberish_detector.analyze(normalized)
        classification = self._classifier.classify_fast_path(
            normalized,
            gibberish_result=gibberish_result,
            allow_offline_heuristic_fallback=True,
        )
        assert classification is not None
        return self._to_gateway_response(
            classification,
            request_id=request_id,
            normalized_message=normalized,
        )

    async def evaluate_async(
        self, request: ResearchRequest, *, request_id: str
    ) -> GatewayResponse:
        """Async hybrid pipeline: fast-path rules + Gemini semantic classification."""
        normalized = self.validator.validate(request.message)
        gibberish_result = self.gibberish_detector.analyze(normalized)
        classification = await self._classifier.classify(
            normalized,
            gibberish_result=gibberish_result,
            request_id=request_id,
        )
        return self._to_gateway_response(
            classification,
            request_id=request_id,
            normalized_message=normalized,
        )

    @staticmethod
    def _to_gateway_response(
        classification: ClassificationResult,
        *,
        request_id: str,
        normalized_message: str,
    ) -> GatewayResponse:
        return GatewayResponse(
            success=True,
            request_id=request_id,
            intent=classification.intent,
            normalized_message=normalized_message,
            requires_clarification=classification.requires_clarification,
            response_message=classification.user_response,
            research_allowed=classification.research_allowed,
            error=None,
        )
