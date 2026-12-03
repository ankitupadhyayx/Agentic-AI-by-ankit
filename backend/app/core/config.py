"""Centralized application configuration powered by Pydantic Settings."""

from functools import lru_cache
from typing import Any, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed application settings loaded from environment variables and .env files.

    Gemini and Tavily credentials are intentionally optional in Phase 1 so the
    foundation and input gateway can start and run isolated tests offline.
    """

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    APP_NAME: str = "ResearchPilot"
    APP_ENV: Literal["development", "test", "staging", "production"] = "development"
    APP_DEBUG: bool = False
    API_V1_PREFIX: str = "/api/v1"

    GEMINI_ENABLED: bool = True
    GEMINI_API_KEY: SecretStr | None = None
    GEMINI_MODEL: str | None = None
    GEMINI_TIMEOUT_SECONDS: float = Field(default=15.0, gt=0.0)
    GEMINI_MAX_RETRIES: int = Field(default=1, ge=0, le=3)
    GEMINI_RETRY_BACKOFF_SECONDS: float = Field(default=0.5, ge=0.0, le=10.0)
    CLASSIFICATION_HIGH_CONFIDENCE_THRESHOLD: float = Field(default=0.80, ge=0.0, le=1.0)
    CLASSIFICATION_MEDIUM_CONFIDENCE_THRESHOLD: float = Field(default=0.60, ge=0.0, le=1.0)
    TAVILY_API_KEY: SecretStr | None = None
    TAVILY_ENABLED: bool = True
    TAVILY_TIMEOUT_SECONDS: float = Field(default=20.0, gt=0.0)
    TAVILY_MAX_RESULTS: int = Field(default=10, ge=1, le=20)
    TAVILY_MAX_QUERIES: int = Field(default=5, ge=1, le=10)
    TAVILY_MAX_CONCURRENCY: int = Field(default=3, ge=1, le=5)
    TAVILY_MAX_RETRIES: int = Field(default=1, ge=0, le=3)
    TAVILY_RETRY_BACKOFF_SECONDS: float = Field(default=0.5, ge=0.0, le=10.0)

    SEARCH_MAX_RESULTS_PER_QUERY: int = Field(default=10, ge=1, le=20)
    SEARCH_MAX_TOTAL_RESULTS: int = Field(default=20, ge=1, le=50)
    SEARCH_MAX_CONCURRENT_QUERIES: int = Field(default=3, ge=1, le=5)

    SOURCE_RANKING_RELEVANCE_WEIGHT: float = Field(default=0.45, ge=0.0, le=1.0)
    SOURCE_RANKING_FRESHNESS_WEIGHT: float = Field(default=0.20, ge=0.0, le=1.0)
    SOURCE_RANKING_QUALITY_WEIGHT: float = Field(default=0.20, ge=0.0, le=1.0)
    SOURCE_RANKING_DIVERSITY_WEIGHT: float = Field(default=0.15, ge=0.0, le=1.0)

    EXTRACTION_ENABLED: bool = True
    EXTRACTION_TIMEOUT_SECONDS: float = Field(default=15.0, gt=0.0)
    EXTRACTION_MAX_REDIRECTS: int = Field(default=3, ge=0, le=10)
    EXTRACTION_MAX_RESPONSE_BYTES: int = Field(default=2_097_152, ge=1024, le=10_485_760)
    EXTRACTION_MAX_DECOMPRESSED_BYTES: int = Field(default=4_194_304, ge=1024, le=20_971_520)
    EXTRACTION_MAX_TEXT_LENGTH: int = Field(default=50_000, ge=500, le=200_000)
    EXTRACTION_MAX_CONCURRENCY: int = Field(default=3, ge=1, le=10)
    EXTRACTION_ALLOWED_CONTENT_TYPES: list[str] = Field(
        default_factory=lambda: [
            "text/html",
            "application/xhtml+xml",
            "text/plain",
        ]
    )

    DATABASE_URL: str = (
        "postgresql+psycopg://researchpilot:researchpilot@localhost:5432/researchpilot"
    )

    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    MIN_INPUT_LENGTH: int = Field(default=2, ge=1)
    MAX_INPUT_LENGTH: int = Field(default=2000, ge=2)

    RATE_LIMIT_REQUESTS: int = Field(default=20, ge=1)
    RATE_LIMIT_WINDOW_SECONDS: int = Field(default=60, ge=1)
    REQUEST_TIMEOUT_SECONDS: float = Field(default=30.0, gt=0.0)

    # Phase 3 Planning, Tooling & Orchestration Limits
    MAX_TASKS_PER_PLAN: int = Field(default=10, ge=1, le=50)
    MAX_DEPENDENCY_DEPTH: int = Field(default=6, ge=1, le=20)
    MAX_PARALLEL_TASKS: int = Field(default=3, ge=1, le=10)
    MAX_TASK_TIMEOUT_SECONDS: float = Field(default=60.0, gt=0.0, le=300.0)
    MAX_EXECUTION_DURATION_SECONDS: float = Field(default=300.0, gt=0.0, le=3600.0)
    MAX_TASK_RETRIES: int = Field(default=1, ge=0, le=5)
    TASK_RETRY_BACKOFF_SECONDS: float = Field(default=0.25, ge=0.0, le=10.0)
    MAX_TOTAL_TOOL_CALLS: int = Field(default=15, ge=1, le=100)
    MAX_PLANNING_RETRIES: int = Field(default=1, ge=0, le=3)
    MAX_CONCURRENT_EXECUTIONS: int = Field(default=5, ge=1, le=50)
    PLANNING_MAX_TOTAL_ESTIMATED_SECONDS: float = Field(default=300.0, gt=0.0)
    CALCULATOR_MAX_EXPRESSION_LENGTH: int = Field(default=256, ge=16, le=2048)
    CALCULATOR_MAX_EXPONENT: float = Field(default=1000.0, gt=0.0)
    CALCULATOR_MAX_MAGNITUDE: float = Field(default=1e15, gt=0.0)

    # Phase 5 Evidence Intelligence & Report Synthesis
    EVIDENCE_MIN_PASSAGE_CHARS: int = Field(default=40, ge=10, le=500)
    EVIDENCE_MAX_PASSAGE_CHARS: int = Field(default=800, ge=100, le=4000)
    EVIDENCE_MAX_PASSAGES_PER_SOURCE: int = Field(default=12, ge=1, le=50)
    EVIDENCE_MAX_TOTAL_PASSAGES: int = Field(default=60, ge=1, le=300)
    EVIDENCE_ENABLE_LLM_SELECTION: bool = True
    CLAIM_MAX_PER_EXECUTION: int = Field(default=15, ge=1, le=50)
    REPORT_MAX_REPAIR_ATTEMPTS: int = Field(default=1, ge=0, le=3)
    REPORT_LLM_MAX_TOKENS: int = Field(default=4096, ge=512, le=8192)
    PHASE5_AUTO_RUN_PIPELINE: bool = True

    # Phase 6 Database Pooling, Recovery, Idempotency, Auth & Observability
    DB_POOL_SIZE: int = Field(default=5, ge=1, le=100)
    DB_MAX_OVERFLOW: int = Field(default=10, ge=0, le=100)
    DB_POOL_TIMEOUT_SECONDS: float = Field(default=15.0, gt=0.0, le=120.0)
    DB_POOL_RECYCLE_SECONDS: int = Field(default=1800, ge=60, le=86400)
    DB_CONNECT_TIMEOUT_SECONDS: int = Field(default=5, ge=1, le=60)
    DB_STATEMENT_TIMEOUT_MS: int = Field(default=15000, ge=500, le=300000)

    EXECUTION_HEARTBEAT_INTERVAL_SECONDS: float = Field(default=5.0, ge=0.1, le=120.0)
    EXECUTION_LEASE_SECONDS: float = Field(default=30.0, ge=0.5, le=600.0)
    STALE_EXECUTION_THRESHOLD_SECONDS: float = Field(default=30.0, ge=0.5, le=3600.0)
    RECOVERY_BATCH_SIZE: int = Field(default=50, ge=1, le=500)
    MAX_RECOVERY_ATTEMPTS: int = Field(default=2, ge=0, le=10)
    RECOVERY_AUTO_RESUME: bool = True
    GRACEFUL_SHUTDOWN_TIMEOUT_SECONDS: float = Field(default=10.0, ge=0.5, le=120.0)

    IDEMPOTENCY_TTL_SECONDS: int = Field(default=86400, ge=60, le=604800)
    REPORT_RETENTION_DAYS: int = Field(default=90, ge=1, le=3650)
    EVENT_RETENTION_DAYS: int = Field(default=30, ge=1, le=3650)

    RATE_LIMIT_RESEARCH_REQUESTS: int = Field(default=10, ge=1, le=500)
    RATE_LIMIT_REPORT_REQUESTS: int = Field(default=10, ge=1, le=500)
    RATE_LIMIT_AUTH_REQUESTS: int = Field(default=15, ge=1, le=500)
    MAX_REQUEST_BODY_BYTES: int = Field(default=1_048_576, ge=1024, le=10_485_760)
    HEALTH_CHECK_TIMEOUT_SECONDS: float = Field(default=2.0, gt=0.0, le=30.0)
    EXPOSE_OPENAPI_IN_PRODUCTION: bool = False

    AUTH_SIGNING_SECRET: SecretStr | None = None
    AUTH_TOKEN_TTL_SECONDS: int = Field(default=3600, ge=60, le=604800)
    DIAGNOSTICS_API_KEY: SecretStr | None = None
    REQUIRE_AUTH_FOR_DIAGNOSTICS: bool = True

    METRICS_ENABLED: bool = True
    TRACING_ENABLED: bool = True

    TRUST_PROXY_HEADERS: bool = False
    CORS_ORIGINS: list[str] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )

    @field_validator("API_V1_PREFIX")
    @classmethod
    def normalize_api_prefix(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned.startswith("/"):
            cleaned = f"/{cleaned}"
        return cleaned.rstrip("/") or "/api/v1"

    @field_validator("CORS_ORIGINS", "EXTRACTION_ALLOWED_CONTENT_TYPES", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: Any) -> list[str]:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        if isinstance(value, list):
            return [str(origin).strip() for origin in value if str(origin).strip()]
        raise ValueError("List setting must be a comma-separated string or list.")

    @field_validator("LOG_LEVEL", mode="before")
    @classmethod
    def normalize_log_level(cls, value: str) -> str:
        return value.strip().upper() if isinstance(value, str) else value

    @field_validator("DATABASE_URL")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("DATABASE_URL must not be empty.")
        return cleaned

    @model_validator(mode="after")
    def validate_cross_field_constraints(self) -> "Settings":
        if self.MIN_INPUT_LENGTH > self.MAX_INPUT_LENGTH:
            raise ValueError("MIN_INPUT_LENGTH cannot exceed MAX_INPUT_LENGTH.")

        if self.EVIDENCE_MIN_PASSAGE_CHARS >= self.EVIDENCE_MAX_PASSAGE_CHARS:
            raise ValueError(
                "EVIDENCE_MIN_PASSAGE_CHARS must be strictly less than EVIDENCE_MAX_PASSAGE_CHARS."
            )

        if (
            self.CLASSIFICATION_MEDIUM_CONFIDENCE_THRESHOLD
            > self.CLASSIFICATION_HIGH_CONFIDENCE_THRESHOLD
        ):
            raise ValueError(
                "CLASSIFICATION_MEDIUM_CONFIDENCE_THRESHOLD cannot exceed "
                "CLASSIFICATION_HIGH_CONFIDENCE_THRESHOLD."
            )

        weight_sum = (
            self.SOURCE_RANKING_RELEVANCE_WEIGHT
            + self.SOURCE_RANKING_FRESHNESS_WEIGHT
            + self.SOURCE_RANKING_QUALITY_WEIGHT
            + self.SOURCE_RANKING_DIVERSITY_WEIGHT
        )
        if abs(weight_sum - 1.0) > 1e-6:
            raise ValueError(
                f"Source ranking weights must sum to 1.0 (got {weight_sum:.4f})."
            )

        if self.EXECUTION_LEASE_SECONDS < self.EXECUTION_HEARTBEAT_INTERVAL_SECONDS * 2:
            raise ValueError(
                "EXECUTION_LEASE_SECONDS must be at least 2x EXECUTION_HEARTBEAT_INTERVAL_SECONDS."
            )

        if self.APP_ENV == "production":
            if self.APP_DEBUG:
                raise ValueError("APP_DEBUG must be false in production.")
            if "*" in self.CORS_ORIGINS:
                raise ValueError("Wildcard CORS origins are disallowed in production.")
            if "researchpilot:researchpilot@" in self.DATABASE_URL:
                raise ValueError(
                    "Default placeholder database credentials cannot be used in production."
                )
            if self.DIAGNOSTICS_API_KEY is not None:
                diag = self.DIAGNOSTICS_API_KEY.get_secret_value().strip().lower()
                if diag in {"", "changeme", "placeholder", "your-diagnostics-key"}:
                    raise ValueError(
                        "Placeholder DIAGNOSTICS_API_KEY cannot be used in production."
                    )

        return self

    @property
    def is_production(self) -> bool:
        """Return whether the application is configured for production deployment."""
        return self.APP_ENV == "production"


@lru_cache
def get_settings() -> Settings:
    """Return cached Settings instance; call get_settings.cache_clear() in tests."""
    return Settings()
