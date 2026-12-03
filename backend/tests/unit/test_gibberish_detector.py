"""Unit tests for multi-signal GibberishDetector."""

import pytest

from app.gateway.gibberish_detector import GibberishDetector


@pytest.fixture
def detector() -> GibberishDetector:
    return GibberishDetector()


@pytest.mark.parametrize(
    "gibberish_input",
    [
        "asdfghjkl",
        "qwertyuiop",
        "zxcvbnm",
        "aaaaaaaaaa",
        "asdasdasd",
        "xkjqzwvptm",
        "!@# x $%^ &*() ~`",
    ],
)
def test_detects_clear_gibberish(detector: GibberishDetector, gibberish_input: str) -> None:
    result = detector.analyze(gibberish_input)
    assert result.is_gibberish is True
    assert len(result.reasons) >= 1


@pytest.mark.parametrize(
    "valid_input",
    [
        "AI",
        "ML",
        "RAG",
        "SQL",
        "API",
        "FastAPI",
        "Python",
        "React",
        "C++",
        ".NET",
        "Explain Python decorators",
        "What is RAG?",
        "Research AI agents",
        "How does PostgreSQL B-tree indexing work?",
        "Compare FastAPI vs Django REST framework for property management systems",
        "Analyze https://example.com/docs?token=xkjqzw12345",
        "https://fastapi.tiangolo.com/tutorial/",
        "什么是RAG技术",
    ],
)
def test_preserves_valid_acronyms_technical_queries_and_urls(
    detector: GibberishDetector, valid_input: str
) -> None:
    result = detector.analyze(valid_input)
    assert result.is_gibberish is False


def test_marks_unknown_isolated_token_as_uncertain_not_gibberish(
    detector: GibberishDetector,
) -> None:
    result = detector.analyze("ZKP")
    assert result.is_gibberish is False
