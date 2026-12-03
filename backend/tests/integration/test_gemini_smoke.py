"""Optional live Gemini API smoke test (skipped unless explicitly opted in)."""

import os

from fastapi.testclient import TestClient
import pytest

from app.classification.schemas import IntentCategory
from app.core.config import get_settings
from app.main import create_app


def _live_smoke_enabled() -> bool:
    if os.getenv("RUN_LIVE_GEMINI_TESTS") != "1":
        return False
    get_settings.cache_clear()
    settings = get_settings()
    return bool(
        settings.GEMINI_ENABLED
        and settings.GEMINI_API_KEY is not None
        and settings.GEMINI_MODEL
    )


@pytest.mark.skipif(
    not _live_smoke_enabled(),
    reason="Set RUN_LIVE_GEMINI_TESTS=1 with valid GEMINI_API_KEY and GEMINI_MODEL to run.",
)
def test_live_gemini_classification_smoke() -> None:
    app = create_app()
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/gateway/validate",
            json={"message": "Compare RAG and fine-tuning for enterprise knowledge systems."},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["success"] is True
        assert body["intent"] == IntentCategory.RESEARCH.value
        assert body["research_allowed"] is True
