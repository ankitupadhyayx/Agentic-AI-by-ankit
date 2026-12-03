"""Pydantic schemas for SSRF-safe content extraction results and parsed HTML."""

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field


class ValidatedURL(BaseModel):
    """Parsed public HTTP/HTTPS target validated against SSRF rules."""

    original_url: str
    scheme: Literal["http", "https"]
    hostname: str
    port: int
    path_and_query: str


class ParsedHTMLContent(BaseModel):
    """Sanitized structured text and metadata extracted from HTML."""

    title: str | None = None
    main_text: str
    meta_description: str | None = None
    published_at: datetime | None = None
    author: str | None = None
    canonical_link: str | None = None


class ExtractedContent(BaseModel):
    """Normalized extracted article/document returned by SafeContentExtractor."""

    original_url: str
    canonical_url: str
    final_url: str
    domain: str
    title: str | None = None
    main_text: str
    meta_description: str | None = None
    published_at: datetime | None = None
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    author: str | None = None
    canonical_link: str | None = None
    content_type: str
    redirect_count: int = Field(default=0, ge=0)
    duration_ms: float = Field(ge=0.0)


class ExtractionBatchItem(BaseModel):
    """Per-URL outcome in multi-URL extraction preserving partial successes."""

    original_url: str
    canonical_url: str | None = None
    status: Literal["EXTRACTED", "FAILED"]
    content: ExtractedContent | None = None
    error_code: str | None = None
    error_message: str | None = None
    is_unsafe_url: bool = False
