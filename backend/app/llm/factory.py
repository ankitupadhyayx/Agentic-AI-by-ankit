"""LLM provider factory wiring centralized Settings to concrete adapters."""

from app.core.config import Settings
from app.llm.base import LLMProvider
from app.llm.gemini_provider import GeminiLLMProvider


def create_llm_provider(settings: Settings) -> LLMProvider | None:
    """Construct the configured LLMProvider, or return None when Gemini is disabled."""
    if not settings.GEMINI_ENABLED:
        return None

    api_key = (
        settings.GEMINI_API_KEY.get_secret_value()
        if settings.GEMINI_API_KEY is not None
        else None
    )
    return GeminiLLMProvider(
        api_key=api_key,
        model=settings.GEMINI_MODEL,
        timeout_seconds=settings.GEMINI_TIMEOUT_SECONDS,
        max_retries=settings.GEMINI_MAX_RETRIES,
        retry_backoff_seconds=settings.GEMINI_RETRY_BACKOFF_SECONDS,
    )
