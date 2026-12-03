"""Deterministic, explainable source deduplication preserving provenance and best metadata."""

import re

from app.search.schemas import DeduplicationResult, DuplicateGroup, SearchResult

_WORD_RE = re.compile(r"[a-z0-9]+")


def _token_similarity(a: str, b: str) -> float:
    tokens_a = set(_WORD_RE.findall(a.lower()))
    tokens_b = set(_WORD_RE.findall(b.lower()))
    if not tokens_a or not tokens_b:
        return 0.0
    return len(tokens_a & tokens_b) / len(tokens_a | tokens_b)


class SourceDeduplicator:
    """Detects exact, canonical, cross-query, and conservative near-duplicate sources."""

    def __init__(
        self,
        *,
        near_dup_title_threshold: float = 0.90,
        near_dup_snippet_threshold: float = 0.70,
    ) -> None:
        self._title_threshold = near_dup_title_threshold
        self._snippet_threshold = near_dup_snippet_threshold

    def deduplicate(self, results: list[SearchResult]) -> DeduplicationResult:
        """Deduplicate search results while merging metadata and query provenance."""
        by_canonical: dict[str, SearchResult] = {}
        groups_by_key: dict[str, DuplicateGroup] = {}
        duplicate_count = 0

        for candidate in results:
            match_key = candidate.canonical_url
            reason: str | None = None

            if match_key in by_canonical:
                existing = by_canonical[match_key]
                reason = (
                    "exact_url_match"
                    if existing.url == candidate.url
                    else "canonical_url_match"
                )
            else:
                # Conservative near-duplicate check ONLY on identical domain with both
                # near-identical title and high snippet overlap (prevents false merges).
                near_key = self._find_near_duplicate_key(candidate, by_canonical)
                if near_key is not None:
                    match_key = near_key
                    reason = "same_domain_title_and_snippet_similarity"

            if reason is None:
                copied = candidate.model_copy(deep=True)
                by_canonical[match_key] = copied
                continue

            duplicate_count += 1
            existing = by_canonical[match_key]
            merged = self._merge_sources(existing, candidate)
            by_canonical[match_key] = merged

            group = groups_by_key.get(match_key)
            if group is None:
                group = DuplicateGroup(
                    canonical_url=merged.canonical_url,
                    kept_url=merged.url,
                    duplicate_urls=[],
                    reasons=[],
                )
                groups_by_key[match_key] = group
            group.kept_url = merged.url
            if candidate.url not in group.duplicate_urls:
                group.duplicate_urls.append(candidate.url)
            if reason not in group.reasons:
                group.reasons.append(reason)

        return DeduplicationResult(
            unique_sources=list(by_canonical.values()),
            duplicate_count=duplicate_count,
            duplicate_groups=list(groups_by_key.values()),
        )

    def _find_near_duplicate_key(
        self,
        candidate: SearchResult,
        existing_map: dict[str, SearchResult],
    ) -> str | None:
        for key, existing in existing_map.items():
            if existing.domain != candidate.domain:
                continue
            title_sim = _token_similarity(existing.title, candidate.title)
            if title_sim < self._title_threshold:
                continue
            # Require substantial snippet overlap too so distinct pages with similar titles stay separate.
            if not existing.snippet or not candidate.snippet:
                continue
            snippet_sim = _token_similarity(existing.snippet, candidate.snippet)
            if snippet_sim >= self._snippet_threshold:
                return key
        return None

    @staticmethod
    def _merge_sources(primary: SearchResult, incoming: SearchResult) -> SearchResult:
        queries: list[str] = list(primary.discovered_by_queries)
        for q in incoming.discovered_by_queries:
            if q not in queries:
                queries.append(q)

        best_title = (
            incoming.title
            if len(incoming.title.strip()) > len(primary.title.strip())
            else primary.title
        )
        best_snippet = (
            incoming.snippet
            if len(incoming.snippet.strip()) > len(primary.snippet.strip())
            else primary.snippet
        )
        best_published = primary.published_at or incoming.published_at
        if primary.published_at and incoming.published_at:
            best_published = max(primary.published_at, incoming.published_at)

        best_rank = min(primary.provider_rank, incoming.provider_rank)
        best_raw_score = primary.raw_score
        if incoming.raw_score is not None:
            best_raw_score = (
                max(primary.raw_score, incoming.raw_score)
                if primary.raw_score is not None
                else incoming.raw_score
            )

        prefer_incoming = (best_raw_score == incoming.raw_score and primary.raw_score != best_raw_score) or (
            len(incoming.snippet) > len(primary.snippet) and incoming.provider_rank <= primary.provider_rank
        )
        kept_url = incoming.url if prefer_incoming else primary.url

        merged_meta = dict(primary.metadata)
        merged_meta.update(incoming.metadata)
        merged_meta["merged_duplicate_count"] = int(merged_meta.get("merged_duplicate_count", 0)) + 1

        return primary.model_copy(
            update={
                "url": kept_url,
                "title": best_title,
                "snippet": best_snippet,
                "published_at": best_published,
                "retrieved_at": max(primary.retrieved_at, incoming.retrieved_at),
                "provider_rank": best_rank,
                "raw_score": best_raw_score,
                "discovered_by_queries": queries,
                "metadata": merged_meta,
            }
        )
