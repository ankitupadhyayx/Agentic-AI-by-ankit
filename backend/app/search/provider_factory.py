"""Factory constructing the configured SearchProvider from Settings."""

from app.core.config import Settings
from app.search.base import SearchProvider
from app.search.tavily_provider import TavilySearchProvider


def create_search_provider(settings: Settings) -> SearchProvider:
    """Instantiate the configured SearchProvider adapter (Tavily initially)."""
    api_key = (
        settings.TAVILY_API_KEY.get_secret_value()
        if settings.TAVILY_API_KEY is not None
        else None
    )
    return TavilySearchProvider(
        api_key=api_key,
        enabled=settings.TAVILY_ENABLED,
        timeout_seconds=settings.TAVILY_TIMEOUT_SECONDS,
        max_retries=settings.TAVILY_MAX_RETRIES,
        retry_backoff_seconds=settings.TAVILY_RETRY_BACKOFF_SECONDS,
    )
