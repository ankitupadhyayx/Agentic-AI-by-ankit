"""Allowlisted ContentExtractionTool backed by SafeContentExtractor."""

import time
from typing import Any

from app.extraction.exceptions import ExtractionError, ExtractionTimeoutError
from app.extraction.extractor import SafeContentExtractor
from app.tools.base import BaseTool
from app.tools.exceptions import (
    ToolDisabledError,
    ToolExecutionError,
    ToolInputValidationError,
    ToolTimeoutError,
)
from app.tools.schemas import ContentExtractionInput, ContentExtractionOutput


class ContentExtractionTool(BaseTool[ContentExtractionInput, ContentExtractionOutput]):
    """Registered content_extract tool fetching clean readable text from public web URLs."""

    def __init__(
        self,
        *,
        extractor: SafeContentExtractor,
        enabled: bool = True,
        timeout_seconds: float = 30.0,
        max_urls_per_task: int = 5,
    ) -> None:
        self._extractor = extractor
        self._enabled = enabled
        self._timeout_seconds = timeout_seconds
        self._max_urls_per_task = max_urls_per_task

    @property
    def name(self) -> str:
        return "content_extract"

    @property
    def description(self) -> str:
        return (
            "Safely fetch and extract readable article text and metadata from public web URLs "
            "or from top-ranked sources already discovered in this research execution."
        )

    @property
    def input_description(self) -> str:
        return (
            'Parameters: {"use_execution_sources": true, "max_urls": 5} to extract top '
            'search sources from the current execution, OR {"urls": "<url>"} / {"url": "<url>"}.'
        )

    @property
    def output_description(self) -> str:
        return (
            "Batch extraction output containing per-URL extracted readable text, metadata, "
            "and failure isolation status."
        )

    @property
    def input_schema(self) -> type[ContentExtractionInput]:
        return ContentExtractionInput

    @property
    def output_schema(self) -> type[ContentExtractionOutput]:
        return ContentExtractionOutput

    @property
    def timeout_seconds(self) -> float:
        return self._timeout_seconds

    @property
    def enabled(self) -> bool:
        return self._enabled

    def validate_input(
        self, raw_input: dict[str, Any] | ContentExtractionInput
    ) -> ContentExtractionInput:
        parsed = super().validate_input(raw_input)
        if len(parsed.urls) > self._max_urls_per_task:
            raise ToolInputValidationError(
                self.name,
                f"Exceeded maximum of {self._max_urls_per_task} URLs per content_extract task.",
            )
        return parsed

    async def _execute(self, parsed_input: ContentExtractionInput) -> ContentExtractionOutput:
        if not self._enabled or not self._extractor.enabled:
            raise ToolDisabledError(self.name)

        if len(parsed_input.urls) > self._max_urls_per_task:
            raise ToolInputValidationError(
                self.name,
                f"Exceeded maximum of {self._max_urls_per_task} URLs per content_extract task.",
            )

        if not parsed_input.urls:
            if parsed_input.use_execution_sources:
                return ContentExtractionOutput(
                    total_requested=0,
                    extracted_count=0,
                    failed_count=0,
                    partial_failure=False,
                    items=[],
                    duration_ms=0.0,
                )
            raise ToolInputValidationError(
                self.name,
                "At least one URL is required for content extraction.",
            )

        target_urls = parsed_input.urls[: parsed_input.max_urls]
        start = time.perf_counter()

        try:
            items = await self._extractor.extract_many(target_urls)
        except ExtractionTimeoutError as exc:
            raise ToolTimeoutError(self.name, self._timeout_seconds) from exc
        except ExtractionError as exc:
            raise ToolExecutionError(
                self.name,
                exc.message,
                retryable=exc.retryable,
                code=exc.code,
            ) from exc

        extracted_count = sum(1 for item in items if item.status == "EXTRACTED")
        failed_count = len(items) - extracted_count

        if items and extracted_count == 0:
            if any(item.error_code == "EXTRACTION_DISABLED" for item in items):
                raise ToolDisabledError(self.name)
            if all(item.is_unsafe_url for item in items):
                raise ToolInputValidationError(
                    self.name,
                    items[0].error_message or "Target URL blocked by SSRF security policy.",
                )
            if len(items) == 1 and items[0].error_code == "EXTRACTION_TIMEOUT":
                raise ToolTimeoutError(self.name, self._timeout_seconds)

        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        return ContentExtractionOutput(
            total_requested=len(target_urls),
            extracted_count=extracted_count,
            failed_count=failed_count,
            partial_failure=(extracted_count > 0 and failed_count > 0),
            items=items,
            duration_ms=elapsed_ms,
        )
