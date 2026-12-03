"""Unit tests for configuration, secret log redaction, and database foundation."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.logging import redact_sensitive_text
from app.core.request_context import sanitize_or_create_request_id
from app.persistence.database import DatabaseManager


def test_settings_start_without_external_api_credentials() -> None:
    settings = Settings(
        APP_ENV="development",
        GEMINI_API_KEY=None,
        GEMINI_MODEL=None,
        TAVILY_API_KEY=None,
    )
    assert settings.APP_NAME == "ResearchPilot"
    assert settings.GEMINI_API_KEY is None
    assert settings.TAVILY_API_KEY is None


def test_settings_reject_invalid_length_bounds_and_insecure_production() -> None:
    with pytest.raises(ValidationError):
        Settings(MIN_INPUT_LENGTH=50, MAX_INPUT_LENGTH=10)

    with pytest.raises(ValidationError):
        Settings(APP_ENV="production", APP_DEBUG=True)

    with pytest.raises(ValidationError):
        Settings(APP_ENV="production", CORS_ORIGINS=["*"])


def test_sensitive_data_redaction_scrubs_credentials() -> None:
    sample = (
        "Failed calling url with api_key=secret123 "
        "Authorization: Bearer abc.def.ghi "
        "AIzaSyDummyKeyValue1234567890 "
        "tvly-DummySearchKey123456"
    )
    redacted = redact_sensitive_text(sample)
    assert "secret123" not in redacted
    assert "abc.def.ghi" not in redacted
    assert "AIzaSyDummyKeyValue1234567890" not in redacted
    assert "tvly-DummySearchKey123456" not in redacted


def test_request_id_sanitization_rejects_crlf_injection() -> None:
    assert sanitize_or_create_request_id("trace-123_abc") == "trace-123_abc"
    generated = sanitize_or_create_request_id("bad\r\nheader-injection")
    assert "\r" not in generated and "\n" not in generated and generated != "bad\r\nheader-injection"


def test_database_manager_supports_sqlite_and_lazy_postgres_engine() -> None:
    sqlite_db = DatabaseManager("sqlite+pysqlite:///:memory:")
    try:
        assert sqlite_db.check_health() is True
        with sqlite_db.session_scope() as session:
            assert session.bind is sqlite_db.engine
    finally:
        sqlite_db.dispose()

    # Creating a PostgreSQL engine must not require a live PostgreSQL server at startup.
    pg_db = DatabaseManager("postgresql+psycopg://user:pass@localhost:5432/researchpilot")
    try:
        assert pg_db.engine.url.drivername == "postgresql+psycopg"
    finally:
        pg_db.dispose()
