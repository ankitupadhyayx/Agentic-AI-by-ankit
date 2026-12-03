"""Explainable deterministic ranking combining relevance, freshness, quality, and diversity."""

from datetime import datetime, timezone
import re
from typing import Iterable

from pydantic import BaseModel, Field, model_validator

from app.search.schemas import ScoreBreakdown, SearchResult

_WORD_RE = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset(
    {
        "the", "a", "an", "and", "or", "for", "of", "to", "in", "on", "with",
        "by", "is", "are", "was", "were", "what", "how", "why", "latest",
    }
)


class RankingWeights(BaseModel):
    """Configurable, validated weights summing to 1.0."""

    relevance: float = Field(default=0.45, ge=0.0, le=1.0)
    freshness: float = Field(default=0.20, ge=0.0, le=1.0)
    quality: float = Field(default=0.20, ge=0.0, le=1.0)
    diversity: float = Field(default=0.15, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def validate_sum(self) -> "RankingWeights":
        total = self.relevance + self.freshness + self.quality + self.diversity
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"Ranking weights must sum to 1.0 (got {total:.4f}).")
        return self


def _keywords(text: str) -> set[str]:
    tokens = set(_WORD_RE.findall(text.lower()))
    filtered = {t for t in tokens if len(t) > 1 and t not in _STOPWORDS}
    return filtered or tokens


def _clamp01(value: float) -> float:
    return round(max(0.0, min(1.0, value)), 4)


class SourceRanker:
    """Computes explainable relevance, freshness, quality, and diversity rankings."""

    def __init__(
        self,
        *,
        weights: RankingWeights | None = None,
        freshness_half_life_days: float = 180.0,
    ) -> None:
        self._weights = weights or RankingWeights()
        self._half_life_days = max(1.0, freshness_half_life_days)

    def rank(
        self,
        sources: list[SearchResult],
        *,
        queries: Iterable[str],
        reference_time: datetime | None = None,
    ) -> list[SearchResult]:
        """Score and deterministically sort sources without trusting raw provider scores blindly."""
        if not sources:
            return []

        now = reference_time or datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)

        query_list = [q.strip() for q in queries if q and q.strip()]
        query_text = " ".join(query_list)
        query_terms = _keywords(query_text)

        # First pass computes query-intrinsic signals (relevance, freshness, quality).
        preliminary: list[tuple[SearchResult, float, float, float, dict]] = []
        for src in sources:
            rel_score, rel_signals = self._score_relevance(src, query_terms, query_list)
            fresh_score, fresh_signals = self._score_freshness(src, now=now)
            qual_score, qual_signals = self._score_quality(src)
            base_score = (
                self._weights.relevance * rel_score
                + self._weights.freshness * fresh_score
                + self._weights.quality * qual_score
            )
            preliminary.append(
                (
                    src,
                    rel_score,
                    fresh_score,
                    qual_score,
                    {
                        "base_score": round(base_score, 4),
                        "relevance": rel_signals,
                        "freshness": fresh_signals,
                        "quality": qual_signals,
                    },
                )
            )

        # Sort preliminarily so the strongest source from each domain gets full diversity credit.
        preliminary.sort(
            key=lambda item: (-item[4]["base_score"], -item[1], item[0].provider_rank, item[0].canonical_url)
        )

        domain_counts: dict[str, int] = {}
        ranked: list[SearchResult] = []
        for src, rel_score, fresh_score, qual_score, sig_dict in preliminary:
            seen_count = domain_counts.get(src.domain, 0)
            domain_counts[src.domain] = seen_count + 1
            div_score = self._score_diversity(seen_count)

            final_score = _clamp01(
                self._weights.relevance * rel_score
                + self._weights.freshness * fresh_score
                + self._weights.quality * qual_score
                + self._weights.diversity * div_score
            )

            breakdown = ScoreBreakdown(
                relevance=rel_score,
                freshness=fresh_score,
                quality=qual_score,
                diversity=div_score,
                final_score=final_score,
                signals={
                    "relevance": sig_dict["relevance"],
                    "freshness": sig_dict["freshness"],
                    "quality": sig_dict["quality"],
                    "domain_occurrence_index": seen_count + 1,
                },
            )
            updated_meta = dict(src.metadata)
            updated_meta["score_breakdown"] = breakdown.model_dump()

            ranked.append(
                src.model_copy(
                    update={
                        "relevance_score": rel_score,
                        "freshness_score": fresh_score,
                        "quality_score": qual_score,
                        "diversity_score": div_score,
                        "final_score": final_score,
                        "metadata": updated_meta,
                    }
                )
            )

        ranked.sort(
            key=lambda s: (-s.final_score, -s.relevance_score, s.provider_rank, s.canonical_url)
        )
        return ranked

    @staticmethod
    def _score_relevance(
        src: SearchResult,
        query_terms: set[str],
        query_list: list[str],
    ) -> tuple[float, dict[str, float]]:
        if not query_terms:
            return 0.5, {"title_coverage": 0.0, "snippet_coverage": 0.0, "phrase_bonus": 0.0}

        title_terms = _keywords(src.title)
        snippet_terms = _keywords(src.snippet)

        title_cov = len(query_terms & title_terms) / len(query_terms)
        snippet_cov = len(query_terms & snippet_terms) / len(query_terms)

        combined_lower = f"{src.title} {src.snippet}".lower()
        phrase_hits = sum(1 for q in query_list if len(q) >= 4 and q.lower() in combined_lower)
        phrase_bonus = 1.0 if phrase_hits > 0 else 0.0

        # Multi-query discovery indicates broader cross-query relevance.
        multi_query_bonus = min(1.0, (len(src.discovered_by_queries) - 1) * 0.25)

        score = _clamp01(
            0.50 * title_cov
            + 0.32 * snippet_cov
            + 0.12 * phrase_bonus
            + 0.06 * multi_query_bonus
        )
        return score, {
            "title_coverage": round(title_cov, 4),
            "snippet_coverage": round(snippet_cov, 4),
            "phrase_bonus": phrase_bonus,
        }

    def _score_freshness(
        self, src: SearchResult, *, now: datetime
    ) -> tuple[float, dict[str, object]]:
        if src.published_at is None:
            # Unknown publication date gets a neutral baseline rather than fake recency
            # or harsh penalty against evergreen technical documentation.
            return 0.50, {"date_known": False, "age_days": None}

        pub = src.published_at
        if pub.tzinfo is None:
            pub = pub.replace(tzinfo=timezone.utc)
        age_days = max(0.0, (now - pub).total_seconds() / 86400.0)

        if age_days <= 7:
            score = 1.0
        elif age_days <= 30:
            score = 0.90
        elif age_days <= 90:
            score = 0.80
        else:
            # Exponential decay floored at 0.25 so authoritative older material retains signal.
            decay = 0.5 ** (age_days / self._half_life_days)
            score = _clamp01(max(0.25, decay))

        return score, {"date_known": True, "age_days": round(age_days, 1)}

    @staticmethod
    def _score_quality(src: SearchResult) -> tuple[float, dict[str, object]]:
        https_score = 0.25 if src.canonical_url.startswith("https://") else 0.0
        title_score = 0.25 if len(src.title.strip()) >= 10 else 0.10
        snippet_len = len(src.snippet.strip())
        snippet_score = 0.30 if snippet_len >= 80 else (0.15 if snippet_len >= 20 else 0.0)
        date_score = 0.10 if src.published_at is not None else 0.0
        rank_signal = 0.10 if src.provider_rank <= 5 else 0.05
        total = _clamp01(https_score + title_score + snippet_score + date_score + rank_signal)
        return total, {
            "is_https": bool(https_score),
            "has_published_at": src.published_at is not None,
            "snippet_length": snippet_len,
        }

    @staticmethod
    def _score_diversity(previous_domain_occurrences: int) -> float:
        if previous_domain_occurrences == 0:
            return 1.0
        if previous_domain_occurrences == 1:
            return 0.70
        if previous_domain_occurrences == 2:
            return 0.45
        return 0.25
