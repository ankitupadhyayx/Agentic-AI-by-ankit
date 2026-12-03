"""Official google-genai SDK implementation of LLMProvider."""

import asyncio
from collections.abc import Callable
import time
from typing import Any, TypeVar

from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types
import httpx
from pydantic import BaseModel, ValidationError

from app.llm.base import LLMProvider
from app.llm.exceptions import (
    LLMAuthenticationError,
    LLMConfigurationError,
    LLMProviderError,
    LLMRateLimitError,
    LLMResponseValidationError,
    LLMTimeoutError,
    LLMUnavailableError,
)
from app.llm.schemas import LLMResponse, StructuredGenerationRequest, TokenUsage

SchemaT = TypeVar("SchemaT", bound=BaseModel)

_PLACEHOLDER_API_KEYS = frozenset({"your-gemini-api-key-here", "changeme", "placeholder"})
_PLACEHOLDER_MODELS = frozenset({"your-gemini-model-name", "placeholder"})
_GEMINI_PRUNED_SCHEMA_KEYS = frozenset(
    {
        "minLength",
        "maxLength",
        "pattern",
        "minItems",
        "maxItems",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "format",
        "default",
        "title",
        "description",
    }
)


def _sanitize_gemini_json_schema(node: Any) -> Any:
    """Strip DFA-bloating bounds/metadata while preserving field keys under properties/$defs."""
    if isinstance(node, list):
        return [_sanitize_gemini_json_schema(item) for item in node]
    if not isinstance(node, dict):
        return node

    sanitized: dict[str, Any] = {}
    for key, value in node.items():
        if key in _GEMINI_PRUNED_SCHEMA_KEYS:
            continue
        if key in ("properties", "$defs") and isinstance(value, dict):
            # Keys inside properties and $defs are schema property/type names (e.g. "title"),
            # not JSON Schema metadata annotations, so preserve every key unchanged.
            sanitized[key] = {
                member_key: _sanitize_gemini_json_schema(member_schema)
                for member_key, member_schema in value.items()
            }
        else:
            sanitized[key] = _sanitize_gemini_json_schema(value)
    return sanitized
_BLOCKED_FINISH_REASONS = frozenset(
    {
        "SAFETY",
        "RECITATION",
        "BLOCKLIST",
        "PROHIBITED_CONTENT",
        "SPII",
        "IMAGE_SAFETY",
        "IMAGE_PROHIBITED_CONTENT",
    }
)


class GeminiLLMProvider(LLMProvider):
    """Gemini structured output provider built on the official google-genai SDK.

    Reuses a single genai.Client instance across calls, enforces request timeouts,
    disables duplicate SDK-level retries, and validates outputs strictly via Pydantic.
    """

    def __init__(
        self,
        *,
        api_key: str | None,
        model: str | None,
        timeout_seconds: float = 15.0,
        max_retries: int = 1,
        retry_backoff_seconds: float = 0.5,
        client: Any | None = None,
        client_factory: Callable[..., Any] | None = None,
    ) -> None:
        self._api_key = api_key.strip() if isinstance(api_key, str) else None
        self._model = model.strip() if isinstance(model, str) else None
        self._timeout_seconds = timeout_seconds
        self._max_retries = max_retries
        self._retry_backoff_seconds = retry_backoff_seconds
        self._client: Any | None = client
        self._client_factory = client_factory or genai.Client
        self._client_lock = asyncio.Lock()

    @property
    def provider_name(self) -> str:
        return "gemini"

    @property
    def model_name(self) -> str | None:
        if not self._model or self._model.lower() in _PLACEHOLDER_MODELS:
            return None
        return self._model

    def _validate_configuration(self) -> str:
        if not self._api_key or self._api_key.lower() in _PLACEHOLDER_API_KEYS:
            raise LLMConfigurationError(
                "Gemini API key is not configured.",
                provider=self.provider_name,
            )
        model = self.model_name
        if not model:
            raise LLMConfigurationError(
                "Gemini model is not configured.",
                provider=self.provider_name,
            )
        return model

    async def _get_or_create_client(self) -> Any:
        if self._client is not None:
            return self._client

        async with self._client_lock:
            if self._client is None:
                timeout_ms = max(1, int(self._timeout_seconds * 1000))
                http_options = genai_types.HttpOptions(
                    timeout=timeout_ms,
                    retry_options=genai_types.HttpRetryOptions(attempts=1),
                )
                self._client = self._client_factory(
                    api_key=self._api_key,
                    http_options=http_options,
                )
        return self._client

    async def generate_structured(
        self,
        request: StructuredGenerationRequest,
        response_schema: type[SchemaT],
    ) -> LLMResponse[SchemaT]:
        """Generate structured JSON from Gemini with bounded transient retries."""
        model = self._validate_configuration()
        client = await self._get_or_create_client()

        timeout_s = request.timeout_seconds or self._timeout_seconds
        timeout_ms = max(1, int(timeout_s * 1000))
        json_schema = _sanitize_gemini_json_schema(response_schema.model_json_schema())
        config = genai_types.GenerateContentConfig(
            system_instruction=request.system_instruction,
            temperature=request.temperature,
            max_output_tokens=request.max_output_tokens,
            response_mime_type="application/json",
            response_json_schema=json_schema,
            automatic_function_calling=genai_types.AutomaticFunctionCallingConfig(
                disable=True
            ),
            http_options=genai_types.HttpOptions(
                timeout=timeout_ms,
                retry_options=genai_types.HttpRetryOptions(attempts=1),
            ),
        )

        overall_start = time.perf_counter()
        last_error: LLMProviderError | None = None

        for attempt in range(self._max_retries + 1):
            try:
                raw_response = await asyncio.wait_for(
                    client.aio.models.generate_content(
                        model=model,
                        contents=request.user_content,
                        config=config,
                    ),
                    timeout=timeout_s,
                )
                parsed = self._parse_and_validate_response(raw_response, response_schema)
                usage = self._extract_token_usage(raw_response)
                latency_ms = round((time.perf_counter() - overall_start) * 1000, 2)
                return LLMResponse[SchemaT](
                    parsed=parsed,
                    provider=self.provider_name,
                    model=model,
                    latency_ms=latency_ms,
                    retry_count=attempt,
                    token_usage=usage,
                    response_id=getattr(raw_response, "response_id", None),
                )
            except (asyncio.TimeoutError, TimeoutError) as exc:
                last_error = LLMTimeoutError(provider=self.provider_name)
                if attempt >= self._max_retries:
                    raise last_error from exc
            except genai_errors.APIError as exc:
                mapped = self._map_api_error(exc)
                if not mapped.retryable or attempt >= self._max_retries:
                    raise mapped from exc
                last_error = mapped
            except (httpx.HTTPError, OSError, ConnectionError) as exc:
                last_error = LLMUnavailableError(
                    "Network error while communicating with Gemini.",
                    provider=self.provider_name,
                )
                if attempt >= self._max_retries:
                    raise last_error from exc
            except LLMProviderError:
                raise

            if self._retry_backoff_seconds > 0:
                await asyncio.sleep(self._retry_backoff_seconds * (2**attempt))

        assert last_error is not None
        raise last_error

    def _map_api_error(self, exc: genai_errors.APIError) -> LLMProviderError:
        code = getattr(exc, "code", None)
        msg_lower = str(exc).lower()

        if code in (401, 403) or (
            code == 400
            and any(marker in msg_lower for marker in ("api_key", "api key", "permission", "unauthenticated"))
        ):
            return LLMAuthenticationError(provider=self.provider_name)

        if code == 429:
            return LLMRateLimitError(provider=self.provider_name)

        if code in (500, 502, 503, 504):
            return LLMUnavailableError(provider=self.provider_name)

        if code == 404:
            return LLMProviderError(
                "Configured Gemini model was not found or is no longer available for this API key.",
                provider=self.provider_name,
                code="LLM_MODEL_NOT_FOUND",
                status_code=502,
                retryable=False,
                details={"upstream_status": code, "model": self.model_name},
            )

        return LLMProviderError(
            "Gemini rejected the request due to a non-retryable client error.",
            provider=self.provider_name,
            code="LLM_CLIENT_ERROR",
            status_code=502,
            retryable=False,
            details={"upstream_status": code},
        )

    def _parse_and_validate_response(
        self,
        raw_response: Any,
        response_schema: type[SchemaT],
    ) -> SchemaT:
        candidates = getattr(raw_response, "candidates", None)
        if not candidates:
            prompt_feedback = getattr(raw_response, "prompt_feedback", None)
            block_reason = getattr(prompt_feedback, "block_reason", None)
            raise LLMResponseValidationError(
                "Gemini returned no response candidates.",
                provider=self.provider_name,
                details={"block_reason": str(block_reason) if block_reason else "empty"},
            )

        first_candidate = candidates[0]
        finish_reason = getattr(first_candidate, "finish_reason", None)
        finish_name = getattr(finish_reason, "name", str(finish_reason or ""))
        if any(blocked in finish_name.upper() for blocked in _BLOCKED_FINISH_REASONS):
            raise LLMResponseValidationError(
                "Gemini response was blocked by provider safety policies.",
                provider=self.provider_name,
                details={"finish_reason": finish_name},
            )

        raw_text = self._extract_raw_text(raw_response, first_candidate)
        if not raw_text or not raw_text.strip():
            raise LLMResponseValidationError(
                "Gemini returned an empty structured response.",
                provider=self.provider_name,
            )

        try:
            return response_schema.model_validate_json(raw_text)
        except (ValidationError, ValueError) as exc:
            raise LLMResponseValidationError(
                "Gemini structured output failed schema validation.",
                provider=self.provider_name,
            ) from exc

    @staticmethod
    def _extract_raw_text(raw_response: Any, first_candidate: Any) -> str | None:
        try:
            text_val = getattr(raw_response, "text", None)
            if isinstance(text_val, str) and text_val.strip():
                return text_val
        except ValueError:
            # Some SDK versions raise ValueError on .text when non-text parts exist.
            pass

        content = getattr(first_candidate, "content", None)
        parts = getattr(content, "parts", None) or ()
        chunks = [
            part.text
            for part in parts
            if isinstance(getattr(part, "text", None), str)
        ]
        return "".join(chunks) if chunks else None

    @staticmethod
    def _extract_token_usage(raw_response: Any) -> TokenUsage:
        usage = getattr(raw_response, "usage_metadata", None)
        if usage is None:
            return TokenUsage()
        return TokenUsage(
            prompt_tokens=getattr(usage, "prompt_token_count", None),
            completion_tokens=getattr(usage, "candidates_token_count", None),
            total_tokens=getattr(usage, "total_token_count", None),
        )

    async def close(self) -> None:
        """Close the cached google-genai async client cleanly."""
        if self._client is not None:
            aio_client = getattr(self._client, "aio", None)
            aclose = getattr(aio_client, "aclose", None)
            if callable(aclose):
                await aclose()
            self._client = None
