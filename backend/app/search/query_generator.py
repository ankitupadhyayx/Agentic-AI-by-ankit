"""Deterministic query normalization, deduplication, and bound enforcement."""

import re

from app.search.schemas import NormalizedQuery

_SPACE_RE = re.compile(r"\s+")
_TOKEN_RE = re.compile(r"[A-Za-z0-9]+")


class SearchQueryGenerator:
    """Normalizes, deduplicates, and bounds search queries for an execution."""

    def __init__(
        self,
        *,
        max_queries: int = 5,
        max_query_length: int = 400,
        near_duplicate_threshold: float = 0.85,
    ) -> None:
        self._max_queries = max_queries
        self._max_query_length = max_query_length
        self._near_duplicate_threshold = near_duplicate_threshold

    def prepare_queries(
        self,
        queries: list[str],
        *,
        max_queries_override: int | None = None,
    ) -> list[NormalizedQuery]:
        """Trim, reject empty queries, remove duplicates/near-duplicates, and cap count."""
        limit = (
            min(max_queries_override, self._max_queries)
            if max_queries_override is not None
            else self._max_queries
        )

        prepared: list[NormalizedQuery] = []
        seen_exact: set[str] = set()
        seen_token_sets: list[frozenset[str]] = []

        for raw in queries:
            if not isinstance(raw, str):
                continue
            cleaned = _SPACE_RE.sub(" ", raw).strip()
            if not cleaned:
                continue
            if len(cleaned) > self._max_query_length:
                cleaned = cleaned[: self._max_query_length].rstrip()

            lowered = cleaned.lower()
            if lowered in seen_exact:
                continue

            tokens = frozenset(_TOKEN_RE.findall(lowered))
            if tokens and self._is_near_duplicate(tokens, seen_token_sets):
                continue

            seen_exact.add(lowered)
            if tokens:
                seen_token_sets.append(tokens)

            prepared.append(
                NormalizedQuery(query_id=f"q{len(prepared) + 1}", query=cleaned)
            )
            if len(prepared) >= limit:
                break

        return prepared

    def _is_near_duplicate(
        self,
        tokens: frozenset[str],
        existing_sets: list[frozenset[str]],
    ) -> bool:
        for prev in existing_sets:
            union = len(tokens | prev)
            if union == 0:
                continue
            jaccard = len(tokens & prev) / union
            if jaccard >= self._near_duplicate_threshold:
                return True
        return False
