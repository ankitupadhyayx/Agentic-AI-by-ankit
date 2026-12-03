"""Shared pytest fixtures for ResearchPilot Phase 1 tests."""

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


@pytest.fixture
def test_settings() -> Settings:
    """Create isolated Phase 1 offline settings using SQLite and no external API keys."""
    return Settings(
        _env_file=None,
        APP_ENV="test",
        APP_DEBUG=False,
        DATABASE_URL="sqlite+pysqlite:///:memory:",
        GEMINI_ENABLED=False,
        GEMINI_API_KEY=None,
        GEMINI_MODEL=None,
        TAVILY_API_KEY=None,
        RATE_LIMIT_REQUESTS=20,
        RATE_LIMIT_WINDOW_SECONDS=60,
        LOG_LEVEL="WARNING",
    )


@pytest.fixture
def client(test_settings: Settings) -> TestClient:
    """Provide a FastAPI TestClient running with isolated test settings."""
    app = create_app(settings=test_settings)
    with TestClient(app) as test_client:
        yield test_client
