"""Typed Pydantic schemas for tools, capabilities, calculator, search, and extraction IO."""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.extraction.schemas import ExtractionBatchItem
from app.search.schemas import QueryExecutionStatus, SearchResult


class ToolCapabilityMetadata(BaseModel):
    """Safe tool capability summary exposed to the ResearchPlanner."""

    model_config = ConfigDict(extra="forbid")

    name: str
    purpose: str
    input_description: str
    output_description: str
    enabled: bool = True
    timeout_seconds: float = Field(gt=0.0)


class CalculatorInput(BaseModel):
    """Strict input schema for CalculatorTool."""

    model_config = ConfigDict(extra="forbid")

    expression: str = Field(..., min_length=1, max_length=2048)


class CalculatorOutput(BaseModel):
    """Strict output schema for CalculatorTool."""

    model_config = ConfigDict(extra="forbid")

    expression: str
    result: float
    success: bool = True
    duration_ms: float = Field(ge=0.0)
    tool_name: str = "calculator"


class WebSearchInput(BaseModel):
    """Strict input schema for WebSearchTool accepting scalar or list query parameters."""

    model_config = ConfigDict(extra="forbid")

    queries: list[str] = Field(..., min_length=1, max_length=10)
    max_results_per_query: int = Field(default=5, ge=1, le=20)

    @model_validator(mode="before")
    @classmethod
    def coerce_scalar_queries(cls, raw: Any) -> Any:
        if not isinstance(raw, dict):
            return raw
        data = dict(raw)
        raw_queries = data.get("queries")
        raw_single = data.pop("query", None)

        extracted: list[str] = []
        if isinstance(raw_single, str) and raw_single.strip():
            extracted.append(raw_single.strip())

        if isinstance(raw_queries, str):
            separators = ("\n", ";", "|")
            if any(sep in raw_queries for sep in separators):
                normalized = raw_queries.replace(";", "\n").replace("|", "\n")
                parts = [p.strip() for p in normalized.splitlines() if p.strip()]
                extracted.extend(parts)
            elif raw_queries.strip():
                extracted.append(raw_queries.strip())
        elif isinstance(raw_queries, list):
            extracted.extend(str(item).strip() for item in raw_queries if str(item).strip())
        elif raw_queries is not None:
            return raw

        if extracted or "queries" not in data:
            data["queries"] = extracted
        return data

    @field_validator("queries")
    @classmethod
    def validate_query_items(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in value:
            stripped = item.strip()
            if not stripped:
                continue
            if len(stripped) > 400:
                raise ValueError("Each search query must not exceed 400 characters.")
            cleaned.append(stripped)
        if not cleaned:
            raise ValueError("At least one non-empty search query is required.")
        return cleaned


class WebSearchOutput(BaseModel):
    """Strict structured output returned by WebSearchTool."""

    model_config = ConfigDict(extra="forbid")

    provider: str
    queries_executed: list[QueryExecutionStatus]
    partial_failure: bool
    total_raw_results: int = Field(ge=0)
    unique_sources_count: int = Field(ge=0)
    duplicate_count: int = Field(ge=0)
    sources: list[SearchResult]
    duration_ms: float = Field(ge=0.0)
    tool_name: str = "web_search"


class ContentExtractionInput(BaseModel):
    """Strict input schema for ContentExtractionTool."""

    model_config = ConfigDict(extra="forbid")

    urls: list[str] = Field(default_factory=list, max_length=10)
    use_execution_sources: bool = False
    max_urls: int = Field(default=5, ge=1, le=10)

    @model_validator(mode="before")
    @classmethod
    def coerce_scalar_urls(cls, raw: Any) -> Any:
        if not isinstance(raw, dict):
            return raw
        data = dict(raw)
        raw_urls = data.get("urls")
        raw_single = data.pop("url", None)

        extracted: list[str] = []
        if isinstance(raw_single, str) and raw_single.strip():
            extracted.append(raw_single.strip())

        if isinstance(raw_urls, str):
            normalized = raw_urls.replace(",", "\n").replace(";", "\n").replace("|", "\n")
            for chunk in normalized.splitlines():
                for token in chunk.split():
                    stripped = token.strip()
                    if stripped:
                        extracted.append(stripped)
        elif isinstance(raw_urls, list):
            extracted.extend(str(item).strip() for item in raw_urls if str(item).strip())
        elif raw_urls is not None:
            return raw

        data["urls"] = extracted
        return data

    @field_validator("urls")
    @classmethod
    def validate_url_items(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in value:
            stripped = item.strip()
            if not stripped:
                continue
            if len(stripped) > 2048:
                raise ValueError("URL length exceeds maximum of 2048 characters.")
            cleaned.append(stripped)
        return cleaned

    @model_validator(mode="after")
    def require_urls_unless_execution_sources(self) -> "ContentExtractionInput":
        if not self.use_execution_sources and not self.urls:
            raise ValueError(
                "At least one URL must be provided when use_execution_sources is false."
            )
        return self


class ContentExtractionOutput(BaseModel):
    """Strict structured output returned by ContentExtractionTool."""

    model_config = ConfigDict(extra="forbid")

    total_requested: int = Field(ge=0)
    extracted_count: int = Field(ge=0)
    failed_count: int = Field(ge=0)
    partial_failure: bool
    items: list[ExtractionBatchItem]
    duration_ms: float = Field(ge=0.0)
    tool_name: str = "content_extract"
