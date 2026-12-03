"""Structural and character-level input validator executed before LLM calls."""

import unicodedata

from app.core.exceptions import InputValidationError

_ZERO_WIDTH_CHARS = frozenset({"\u200b", "\u200c", "\u200d", "\ufeff", "\u2060"})


class InputValidator:
    """Validates and normalizes user input while preserving technical syntax and Unicode."""

    def __init__(self, *, min_length: int = 2, max_length: int = 2000) -> None:
        if min_length < 1:
            raise ValueError("min_length must be at least 1.")
        if max_length < min_length:
            raise ValueError("max_length must be >= min_length.")
        self.min_length = min_length
        self.max_length = max_length

    def validate(self, raw_message: str) -> str:
        """Trim, normalize, and validate incoming user text.

        Preserves URLs, Unicode scripts, and technical tokens like 'C++' or '.NET'.
        Raises InputValidationError on empty, over/under-length, or non-alphanumeric input.
        """
        if not isinstance(raw_message, str):
            raise InputValidationError(
                "Input message must be a string.",
                reason="invalid_type",
            )

        if "\x00" in raw_message:
            raise InputValidationError(
                "Input contains unsupported null control characters.",
                reason="control_characters",
            )

        # Normalize combining characters (NFC) without rewriting symbols like '+' or '.'
        cleaned = unicodedata.normalize("NFC", raw_message)
        cleaned = "".join(ch for ch in cleaned if ch not in _ZERO_WIDTH_CHARS)
        cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n").strip()

        if not cleaned:
            raise InputValidationError(
                "Input message cannot be empty or whitespace-only.",
                reason="empty_input",
            )

        length = len(cleaned)
        if length < self.min_length:
            raise InputValidationError(
                f"Input message must be at least {self.min_length} characters long.",
                reason="too_short",
                details={"min_length": self.min_length, "actual_length": length},
            )

        if length > self.max_length:
            raise InputValidationError(
                f"Input message cannot exceed {self.max_length} characters.",
                reason="too_long",
                details={"max_length": self.max_length, "actual_length": length},
            )

        self._ensure_meaningful_characters(cleaned)
        return cleaned

    @staticmethod
    def _ensure_meaningful_characters(text: str) -> None:
        """Reject punctuation-only, symbol-only, or control-only strings."""
        non_space_chars = [ch for ch in text if not ch.isspace()]
        categories = [unicodedata.category(ch) for ch in non_space_chars]

        has_alnum = any(cat.startswith(("L", "N")) for cat in categories)
        if has_alnum:
            return

        if all(cat.startswith("P") for cat in categories):
            raise InputValidationError(
                "Input cannot consist solely of punctuation.",
                reason="punctuation_only",
            )

        if all(cat.startswith("S") for cat in categories):
            raise InputValidationError(
                "Input cannot consist solely of symbols.",
                reason="symbol_only",
            )

        raise InputValidationError(
            "Input must contain meaningful letters or numbers.",
            reason="non_alphanumeric_only",
        )
