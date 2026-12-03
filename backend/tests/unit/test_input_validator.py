"""Unit tests for InputValidator."""

import pytest

from app.core.exceptions import InputValidationError
from app.gateway.validator import InputValidator


@pytest.fixture
def validator() -> InputValidator:
    return InputValidator(min_length=2, max_length=2000)


@pytest.mark.parametrize(
    "raw_input",
    [
        "",
        " ",
        "   \t\n  ",
        "\u200b\ufeff  ",
    ],
)
def test_rejects_empty_and_whitespace_only(validator: InputValidator, raw_input: str) -> None:
    with pytest.raises(InputValidationError) as exc_info:
        validator.validate(raw_input)
    assert exc_info.value.status_code == 422
    assert exc_info.value.details["reason"] == "empty_input"


@pytest.mark.parametrize("raw_input", ["a", "?", "1", "  x  "])
def test_rejects_single_character_input(validator: InputValidator, raw_input: str) -> None:
    with pytest.raises(InputValidationError) as exc_info:
        validator.validate(raw_input)
    assert exc_info.value.details["reason"] == "too_short"


@pytest.mark.parametrize("raw_input", ["...", "?!?", "---", ",,,"])
def test_rejects_punctuation_only_input(validator: InputValidator, raw_input: str) -> None:
    with pytest.raises(InputValidationError) as exc_info:
        validator.validate(raw_input)
    assert exc_info.value.details["reason"] == "punctuation_only"


@pytest.mark.parametrize("raw_input", ["$$$", "+++", "<=>", "🔥🚀"])
def test_rejects_symbol_only_input(validator: InputValidator, raw_input: str) -> None:
    with pytest.raises(InputValidationError) as exc_info:
        validator.validate(raw_input)
    assert exc_info.value.details["reason"] == "symbol_only"


def test_rejects_null_byte_control_characters(validator: InputValidator) -> None:
    with pytest.raises(InputValidationError) as exc_info:
        validator.validate("hello\x00world")
    assert exc_info.value.details["reason"] == "control_characters"


@pytest.mark.parametrize(
    ("raw_input", "expected"),
    [
        ("  AI  ", "AI"),
        ("ML", "ML"),
        ("RAG", "RAG"),
        ("API", "API"),
        ("SQL", "SQL"),
        ("Python", "Python"),
        ("FastAPI", "FastAPI"),
        ("React", "React"),
        ("C++", "C++"),
        (".NET", ".NET"),
        ("C#", "C#"),
    ],
)
def test_preserves_valid_short_acronyms_and_tech_names(
    validator: InputValidator, raw_input: str, expected: str
) -> None:
    assert validator.validate(raw_input) == expected


def test_accepts_maximum_length_valid_input(validator: InputValidator) -> None:
    max_input = "a" * 2000
    assert len(validator.validate(f"  {max_input}  ")) == 2000


def test_rejects_input_exceeding_maximum_length(validator: InputValidator) -> None:
    too_long = "a" * 2001
    with pytest.raises(InputValidationError) as exc_info:
        validator.validate(too_long)
    assert exc_info.value.details["reason"] == "too_long"
    assert exc_info.value.details["actual_length"] == 2001


@pytest.mark.parametrize(
    "unicode_text",
    [
        "Explain naïve Bayes and café pricing",
        "什么是RAG架构",
        "Исследуйте архитектуру FastAPI",
    ],
)
def test_handles_unicode_input_correctly(validator: InputValidator, unicode_text: str) -> None:
    assert validator.validate(f" {unicode_text} ") == unicode_text


def test_accepts_url_input(validator: InputValidator) -> None:
    url = "https://fastapi.tiangolo.com/tutorial/security/?q=oauth2#section"
    assert validator.validate(url) == url
