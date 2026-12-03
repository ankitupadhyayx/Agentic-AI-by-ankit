"""FastAPI application factory, lifespan hooks, middleware, and exception handlers."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.dependencies import resolve_request_id
from app.api.router import api_router
from app.classification.hybrid_classifier import HybridIntentClassifier
from app.classification.policy import ClassificationPolicy
from app.classification.schemas import IntentCategory
from app.core.config import Settings, get_settings
from app.core.exceptions import AppError, InputValidationError
from app.core.logging import configure_logging
from app.evidence.citation_validator import CitationValidator
from app.evidence.claim_extractor import ClaimExtractor
from app.evidence.claim_mapper import ClaimEvidenceMapper
from app.evidence.collector import EvidenceCollector
from app.evidence.conflict_detector import ConflictDetector
from app.evidence.coverage_analyzer import CoverageAnalyzer
from app.evidence.quality_assessor import EvidenceQualityAssessor
from app.evidence.service import EvidenceIntelligenceService
from app.evidence.synthesizer import ReportSynthesisService
from app.extraction.extractor import SafeContentExtractor
from app.gateway.gibberish_detector import GibberishDetector
from app.gateway.rate_limiter import TieredRateLimiter
from app.gateway.schemas import ErrorDetail, GatewayResponse
from app.gateway.service import GatewayService
from app.gateway.validator import InputValidator
from app.llm.base import LLMProvider
from app.llm.factory import create_llm_provider
from app.middleware.request_id import RequestIDMiddleware
from app.middleware.security import (
    JsonContentTypeMiddleware,
    MaxBodySizeMiddleware,
    SecurityHeadersMiddleware,
)
from app.observability.metrics import InMemoryMetricsRecorder
from app.orchestration.execution_manager import InProcessExecutionManager
from app.orchestration.orchestrator import TaskOrchestrator
from app.orchestration.policies import OrchestrationLimits
from app.orchestration.recovery import ExecutionRecoveryService
from app.persistence.database import DatabaseManager
from app.persistence.event_service import ExecutionEventService
from app.persistence.idempotency import IdempotencyService
from app.persistence.repositories import ResearchRepository, SqlAlchemyExecutionStore
from app.planning.planner import ResearchPlanner
from app.planning.validator import PlanValidationLimits, PlanValidator
from app.search.base import SearchProvider
from app.search.deduplicator import SourceDeduplicator
from app.search.provider_factory import create_search_provider
from app.search.query_generator import SearchQueryGenerator
from app.search.ranker import RankingWeights, SourceRanker
from app.search.search_service import MultiQuerySearchService
from app.tools.calculator import CalculatorTool
from app.tools.content_extract import ContentExtractionTool
from app.tools.registry import ToolRegistry
from app.tools.web_search import WebSearchTool

_logger = logging.getLogger(__name__)


def _build_default_tool_registry(
    settings: Settings,
    *,
    search_service: MultiQuerySearchService,
    extractor: SafeContentExtractor,
) -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(
        CalculatorTool(
            max_expression_length=settings.CALCULATOR_MAX_EXPRESSION_LENGTH,
            max_exponent=settings.CALCULATOR_MAX_EXPONENT,
            max_magnitude=settings.CALCULATOR_MAX_MAGNITUDE,
            timeout_seconds=min(10.0, settings.MAX_TASK_TIMEOUT_SECONDS),
        )
    )
    registry.register(
        WebSearchTool(
            search_service=search_service,
            enabled=settings.TAVILY_ENABLED,
            timeout_seconds=min(
                settings.MAX_TASK_TIMEOUT_SECONDS,
                settings.TAVILY_TIMEOUT_SECONDS + 5.0,
            ),
            max_queries_per_task=settings.TAVILY_MAX_QUERIES,
            max_results_per_query=settings.SEARCH_MAX_RESULTS_PER_QUERY,
        )
    )
    registry.register(
        ContentExtractionTool(
            extractor=extractor,
            enabled=settings.EXTRACTION_ENABLED,
            timeout_seconds=min(
                settings.MAX_TASK_TIMEOUT_SECONDS,
                settings.EXTRACTION_TIMEOUT_SECONDS + 15.0,
            ),
            max_urls_per_task=10,
        )
    )
    return registry


def _build_error_payload(
    *,
    request: Request,
    request_id: str,
    intent: IntentCategory | None,
    code: str,
    message: str,
    response_message: str,
    details: dict | None = None,
) -> dict:
    error_detail = ErrorDetail(code=code, message=message, details=details)
    if "/gateway/" in request.url.path:
        payload = GatewayResponse(
            success=False,
            request_id=request_id,
            intent=intent,
            normalized_message=None,
            requires_clarification=False,
            response_message=response_message,
            research_allowed=False,
            error=error_detail,
        )
        return payload.model_dump()

    return {
        "success": False,
        "request_id": request_id,
        "error": error_detail.model_dump(),
    }


def _register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        request_id = resolve_request_id(request)
        headers = dict(exc.headers) if exc.headers else {}
        headers["X-Request-ID"] = request_id
        intent = (
            IntentCategory.INVALID_INPUT
            if isinstance(exc, InputValidationError)
            else None
        )
        return JSONResponse(
            status_code=exc.status_code,
            headers=headers,
            content=_build_error_payload(
                request=request,
                request_id=request_id,
                intent=intent,
                code=exc.code,
                message=exc.message,
                response_message=exc.message,
                details=exc.details,
            ),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        request_id = resolve_request_id(request)
        raw_errors = exc.errors()
        if any(err.get("type") == "json_invalid" for err in raw_errors):
            return JSONResponse(
                status_code=400,
                headers={"X-Request-ID": request_id},
                content=_build_error_payload(
                    request=request,
                    request_id=request_id,
                    intent=IntentCategory.INVALID_INPUT,
                    code="INVALID_JSON",
                    message="Malformed JSON request body.",
                    response_message="Malformed JSON request body.",
                ),
            )
        sanitized_errors = [
            {
                "field": ".".join(str(part) for part in err.get("loc", ())),
                "message": str(err.get("msg", "Invalid field value.")),
                "type": str(err.get("type", "validation_error")),
            }
            for err in raw_errors
        ]
        return JSONResponse(
            status_code=422,
            headers={"X-Request-ID": request_id},
            content=_build_error_payload(
                request=request,
                request_id=request_id,
                intent=IntentCategory.INVALID_INPUT,
                code="REQUEST_VALIDATION_ERROR",
                message="Request payload validation failed.",
                response_message="Invalid request payload. Please provide a valid message.",
                details={"errors": sanitized_errors},
            ),
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        request_id = resolve_request_id(request)
        detail = exc.detail if isinstance(exc.detail, str) else "HTTP request error."
        headers = dict(exc.headers) if exc.headers else {}
        headers["X-Request-ID"] = request_id
        return JSONResponse(
            status_code=exc.status_code,
            headers=headers,
            content=_build_error_payload(
                request=request,
                request_id=request_id,
                intent=None,
                code=f"HTTP_{exc.status_code}",
                message=detail,
                response_message=detail,
            ),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        request_id = resolve_request_id(request)
        _logger.exception("Unhandled application error", extra={"request_id": request_id})
        return JSONResponse(
            status_code=500,
            headers={"X-Request-ID": request_id},
            content=_build_error_payload(
                request=request,
                request_id=request_id,
                intent=None,
                code="INTERNAL_SERVER_ERROR",
                message="An unexpected internal error occurred.",
                response_message="An unexpected internal error occurred. Please try again later.",
            ),
        )


def create_app(
    settings: Settings | None = None,
    *,
    llm_provider: LLMProvider | None = None,
    tool_registry: ToolRegistry | None = None,
    search_provider: SearchProvider | None = None,
    content_extractor: SafeContentExtractor | None = None,
) -> FastAPI:
    """Construct and configure the ResearchPilot FastAPI application."""
    resolved_settings = settings or get_settings()
    configure_logging(resolved_settings.LOG_LEVEL)

    resolved_provider = (
        llm_provider
        if llm_provider is not None
        else create_llm_provider(resolved_settings)
    )
    resolved_search_provider = (
        search_provider
        if search_provider is not None
        else create_search_provider(resolved_settings)
    )
    resolved_search_service = MultiQuerySearchService(
        provider=resolved_search_provider,
        query_generator=SearchQueryGenerator(
            max_queries=resolved_settings.TAVILY_MAX_QUERIES,
        ),
        deduplicator=SourceDeduplicator(),
        ranker=SourceRanker(
            weights=RankingWeights(
                relevance=resolved_settings.SOURCE_RANKING_RELEVANCE_WEIGHT,
                freshness=resolved_settings.SOURCE_RANKING_FRESHNESS_WEIGHT,
                quality=resolved_settings.SOURCE_RANKING_QUALITY_WEIGHT,
                diversity=resolved_settings.SOURCE_RANKING_DIVERSITY_WEIGHT,
            )
        ),
        max_results_per_query=resolved_settings.SEARCH_MAX_RESULTS_PER_QUERY,
        max_total_results=resolved_settings.SEARCH_MAX_TOTAL_RESULTS,
        max_concurrent_queries=resolved_settings.SEARCH_MAX_CONCURRENT_QUERIES,
        timeout_seconds=resolved_settings.TAVILY_TIMEOUT_SECONDS,
    )
    resolved_extractor = (
        content_extractor
        if content_extractor is not None
        else SafeContentExtractor(
            enabled=resolved_settings.EXTRACTION_ENABLED,
            timeout_seconds=resolved_settings.EXTRACTION_TIMEOUT_SECONDS,
            max_redirects=resolved_settings.EXTRACTION_MAX_REDIRECTS,
            max_response_bytes=resolved_settings.EXTRACTION_MAX_RESPONSE_BYTES,
            max_decompressed_bytes=resolved_settings.EXTRACTION_MAX_DECOMPRESSED_BYTES,
            max_text_length=resolved_settings.EXTRACTION_MAX_TEXT_LENGTH,
            max_concurrency=resolved_settings.EXTRACTION_MAX_CONCURRENCY,
            allowed_content_types=resolved_settings.EXTRACTION_ALLOWED_CONTENT_TYPES,
        )
    )
    resolved_registry = tool_registry or _build_default_tool_registry(
        resolved_settings,
        search_service=resolved_search_service,
        extractor=resolved_extractor,
    )
    metrics_recorder = InMemoryMetricsRecorder()
    classification_policy = ClassificationPolicy(
        high_confidence_threshold=resolved_settings.CLASSIFICATION_HIGH_CONFIDENCE_THRESHOLD,
        medium_confidence_threshold=resolved_settings.CLASSIFICATION_MEDIUM_CONFIDENCE_THRESHOLD,
    )
    hybrid_classifier = HybridIntentClassifier(
        llm_provider=resolved_provider,
        policy=classification_policy,
        metrics=metrics_recorder,
    )

    db_manager = DatabaseManager(
        resolved_settings.DATABASE_URL,
        echo=resolved_settings.APP_DEBUG,
        pool_size=resolved_settings.DB_POOL_SIZE,
        max_overflow=resolved_settings.DB_MAX_OVERFLOW,
        pool_timeout=resolved_settings.DB_POOL_TIMEOUT_SECONDS,
        pool_recycle=resolved_settings.DB_POOL_RECYCLE_SECONDS,
        connect_timeout=resolved_settings.DB_CONNECT_TIMEOUT_SECONDS,
        statement_timeout_ms=resolved_settings.DB_STATEMENT_TIMEOUT_MS,
    )
    event_service = ExecutionEventService(db_manager)
    research_repository = ResearchRepository(db_manager, event_service)
    execution_store = SqlAlchemyExecutionStore(research_repository, event_service)
    idempotency_service = IdempotencyService(
        db_manager,
        ttl_seconds=resolved_settings.IDEMPOTENCY_TTL_SECONDS,
    )
    recovery_service = ExecutionRecoveryService(
        research_repository,
        lease_seconds=int(resolved_settings.EXECUTION_LEASE_SECONDS),
        stale_threshold_seconds=int(resolved_settings.STALE_EXECUTION_THRESHOLD_SECONDS),
        max_task_retries=resolved_settings.MAX_TASK_RETRIES,
        metrics_recorder=metrics_recorder,
    )

    plan_limits = PlanValidationLimits(
        max_tasks_per_plan=resolved_settings.MAX_TASKS_PER_PLAN,
        max_dependency_depth=resolved_settings.MAX_DEPENDENCY_DEPTH,
        max_task_timeout_seconds=resolved_settings.MAX_TASK_TIMEOUT_SECONDS,
        max_task_retries=resolved_settings.MAX_TASK_RETRIES,
        max_total_tool_calls=resolved_settings.MAX_TOTAL_TOOL_CALLS,
        max_total_estimated_seconds=resolved_settings.PLANNING_MAX_TOTAL_ESTIMATED_SECONDS,
    )
    plan_validator = PlanValidator(tool_registry=resolved_registry, limits=plan_limits)
    planner = ResearchPlanner(
        llm_provider=resolved_provider,
        tool_registry=resolved_registry,
        validator=plan_validator,
        limits=plan_limits,
        max_planning_retries=resolved_settings.MAX_PLANNING_RETRIES,
        retry_backoff_seconds=resolved_settings.TASK_RETRY_BACKOFF_SECONDS,
        metrics=metrics_recorder,
    )
    orchestration_limits = OrchestrationLimits(
        max_tasks_per_plan=resolved_settings.MAX_TASKS_PER_PLAN,
        max_parallel_tasks=resolved_settings.MAX_PARALLEL_TASKS,
        max_task_timeout_seconds=resolved_settings.MAX_TASK_TIMEOUT_SECONDS,
        max_execution_duration_seconds=resolved_settings.MAX_EXECUTION_DURATION_SECONDS,
        max_task_retries=resolved_settings.MAX_TASK_RETRIES,
        task_retry_backoff_seconds=resolved_settings.TASK_RETRY_BACKOFF_SECONDS,
        max_total_tool_calls=resolved_settings.MAX_TOTAL_TOOL_CALLS,
    )
    citation_validator = CitationValidator()
    evidence_collector = EvidenceCollector(
        llm_provider=resolved_provider,
        min_passage_chars=resolved_settings.EVIDENCE_MIN_PASSAGE_CHARS,
        max_passage_chars=resolved_settings.EVIDENCE_MAX_PASSAGE_CHARS,
        max_passages_per_source=resolved_settings.EVIDENCE_MAX_PASSAGES_PER_SOURCE,
        max_total_passages=resolved_settings.EVIDENCE_MAX_TOTAL_PASSAGES,
        enable_llm_selection=resolved_settings.EVIDENCE_ENABLE_LLM_SELECTION,
        metrics=metrics_recorder,
    )
    claim_extractor = ClaimExtractor(
        llm_provider=resolved_provider,
        max_claims=resolved_settings.CLAIM_MAX_PER_EXECUTION,
        metrics=metrics_recorder,
    )
    conflict_detector = ConflictDetector(
        llm_provider=resolved_provider,
        enable_llm_analysis=True,
        metrics=metrics_recorder,
    )
    report_synthesizer = ReportSynthesisService(
        llm_provider=resolved_provider,
        citation_validator=citation_validator,
        max_repair_attempts=resolved_settings.REPORT_MAX_REPAIR_ATTEMPTS,
        max_output_tokens=resolved_settings.REPORT_LLM_MAX_TOKENS,
        metrics=metrics_recorder,
    )
    evidence_service = EvidenceIntelligenceService(
        repository=research_repository,
        event_service=event_service,
        collector=evidence_collector,
        claim_extractor=claim_extractor,
        claim_mapper=ClaimEvidenceMapper(),
        citation_validator=citation_validator,
        conflict_detector=conflict_detector,
        quality_assessor=EvidenceQualityAssessor(),
        coverage_analyzer=CoverageAnalyzer(),
        synthesizer=report_synthesizer,
        metrics=metrics_recorder,
    )
    orchestrator = TaskOrchestrator(
        planner=planner,
        tool_registry=resolved_registry,
        store=execution_store,
        limits=orchestration_limits,
        evidence_service=evidence_service,
        auto_run_evidence_pipeline=resolved_settings.PHASE5_AUTO_RUN_PIPELINE,
        worker_id=recovery_service.worker_id,
        lease_seconds=int(resolved_settings.EXECUTION_LEASE_SECONDS),
        heartbeat_interval_seconds=resolved_settings.EXECUTION_HEARTBEAT_INTERVAL_SECONDS,
        metrics_recorder=metrics_recorder,
    )
    execution_manager = InProcessExecutionManager(
        orchestrator=orchestrator,
        store=execution_store,
        max_concurrent_executions=resolved_settings.MAX_CONCURRENT_EXECUTIONS,
        recovery_service=recovery_service,
    )

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        try:
            execution_manager.recover_interrupted_on_startup(
                auto_resume=resolved_settings.RECOVERY_AUTO_RESUME
            )
        except SQLAlchemyError as exc:
            _logger.warning(
                "Skipping startup execution recovery because database is unreachable or unmigrated",
                extra={"request_id": "startup", "failure_code": type(exc).__name__},
            )
        _logger.info(
            "ResearchPilot backend initialized",
            extra={
                "request_id": "startup",
                "worker_id": recovery_service.worker_id,
                "operation": "startup",
            },
        )
        try:
            yield
        finally:
            execution_manager.begin_drain()
            await execution_manager.shutdown(
                timeout_seconds=resolved_settings.GRACEFUL_SHUTDOWN_TIMEOUT_SECONDS,
                drain_for_resume=True,
            )
            await resolved_search_provider.close()
            if resolved_provider is not None:
                await resolved_provider.close()
            db_manager.dispose()

    expose_docs = (
        not resolved_settings.is_production
        or resolved_settings.EXPOSE_OPENAPI_IN_PRODUCTION
    )
    application = FastAPI(
        title=resolved_settings.APP_NAME,
        version="0.6.0",
        debug=resolved_settings.APP_DEBUG,
        docs_url="/docs" if expose_docs else None,
        redoc_url="/redoc" if expose_docs else None,
        openapi_url="/openapi.json" if expose_docs else None,
        lifespan=lifespan,
    )

    application.state.settings = resolved_settings
    application.state.llm_provider = resolved_provider
    application.state.search_provider = resolved_search_provider
    application.state.search_service = resolved_search_service
    application.state.content_extractor = resolved_extractor
    application.state.tool_registry = resolved_registry
    application.state.metrics_recorder = metrics_recorder
    application.state.db_manager = db_manager
    application.state.event_service = event_service
    application.state.research_repository = research_repository
    application.state.execution_manager = execution_manager
    application.state.evidence_service = evidence_service
    application.state.idempotency_service = idempotency_service
    application.state.recovery_service = recovery_service
    application.state.rate_limiter = TieredRateLimiter(
        default_requests=resolved_settings.RATE_LIMIT_REQUESTS,
        research_requests=resolved_settings.RATE_LIMIT_RESEARCH_REQUESTS,
        report_requests=resolved_settings.RATE_LIMIT_REPORT_REQUESTS,
        auth_requests=resolved_settings.RATE_LIMIT_AUTH_REQUESTS,
        window_seconds=resolved_settings.RATE_LIMIT_WINDOW_SECONDS,
    )
    application.state.gateway_service = GatewayService(
        validator=InputValidator(
            min_length=resolved_settings.MIN_INPUT_LENGTH,
            max_length=resolved_settings.MAX_INPUT_LENGTH,
        ),
        gibberish_detector=GibberishDetector(),
        classifier=hybrid_classifier,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.CORS_ORIGINS,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
        expose_headers=[
            "X-Request-ID",
            "traceparent",
            "X-Idempotent-Replay",
            "X-RateLimit-Limit",
            "X-RateLimit-Remaining",
            "Retry-After",
        ],
    )
    application.add_middleware(JsonContentTypeMiddleware)
    application.add_middleware(
        MaxBodySizeMiddleware,
        max_body_bytes=resolved_settings.MAX_REQUEST_BODY_BYTES,
    )
    application.add_middleware(
        SecurityHeadersMiddleware,
        is_production=resolved_settings.is_production,
    )
    # Register RequestIDMiddleware last so it executes as the outermost ASGI wrapper.
    application.add_middleware(RequestIDMiddleware)

    _register_exception_handlers(application)
    application.include_router(api_router, prefix=resolved_settings.API_V1_PREFIX)
    return application


app = create_app()
