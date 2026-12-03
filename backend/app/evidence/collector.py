"""EvidenceCollector extracting verbatim provenance-verified passages from ResearchSources."""

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import re
import time
from typing import Any, Protocol
from uuid import UUID

from app.evidence._llm_caller import generate_structured_bounded
from app.evidence.prompts import EVIDENCE_SELECTION_SYSTEM_PROMPT, escape_tag_delimiters
from app.evidence.schemas import (
    EvidenceCollectionSummary,
    EvidenceRecordSchema,
    EvidenceType,
    EvidenceVerificationStatus,
    LLMEvidenceSelectionPayload,
)
from app.llm.base import LLMProvider
from app.llm.schemas import StructuredGenerationRequest
from app.observability.metrics import MetricsRecorder

_WORD_RE = re.compile(r"[A-Za-z0-9]{2,}")
_STAT_RE = re.compile(r"(?:\b\d+(?:\.\d+)?\s*(?:%|ms|s|sec|seconds|gb|mb|kb|rps|req/s|million|billion)\b|\$\s*\d+)", re.IGNORECASE)
_DATE_RE = re.compile(r"\b(?:19|20)\d{2}\b")
_SPACE_COLLAPSE_RE = re.compile(r"\s+")


class SourceLike(Protocol):
    """Protocol satisfied by ResearchSourceRecord ORM models or lightweight test stubs."""

    id: UUID
    execution_id: UUID
    title: str
    url: str
    canonical_url: str
    domain: str
    extracted_text: str | None
    extracted_title: str | None
    extraction_status: str
    extraction_error_code: str | None
    published_at: datetime | None
    retrieved_at: datetime
    extracted_at: datetime | None
    quality_score: float
    relevance_score: float
    final_score: float


@dataclass(frozen=True, slots=True)
class _PassageSegment:
    segment_id: str
    source: SourceLike
    text: str
    char_start: int
    char_end: int
    heuristic_relevance: float
    heuristic_type: EvidenceType


def normalize_passage_for_dedup(text: str) -> str:
    """Normalize text exclusively for duplicate hash comparison (never altering stored quotes)."""
    return _SPACE_COLLAPSE_RE.sub(" ", text.strip().lower())


def compute_quote_hash(source_id: UUID, exact_quote: str) -> str:
    """Stable SHA-256 identity hash scoping uniqueness per source and normalized excerpt."""
    payload = f"{source_id}:{normalize_passage_for_dedup(exact_quote)}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def verify_quote_in_source(
    source_text: str | None, exact_quote: str
) -> tuple[bool, int | None, int | None]:
    """Verify verbatim substring presence of exact_quote in source_text."""
    if not source_text or not exact_quote:
        return False, None, None
    idx = source_text.find(exact_quote)
    if idx < 0:
        return False, None, None
    return True, idx, idx + len(exact_quote)


class EvidenceCollector:
    """Deterministic passage segmentation, provenance preservation, and optional Gemini selection."""

    def __init__(
        self,
        *,
        llm_provider: LLMProvider | None = None,
        min_passage_chars: int = 40,
        max_passage_chars: int = 800,
        max_passages_per_source: int = 12,
        max_total_passages: int = 60,
        enable_llm_selection: bool = False,
        metrics: MetricsRecorder | None = None,
    ) -> None:
        self._llm_provider = llm_provider
        self._min_passage_chars = min_passage_chars
        self._max_passage_chars = max_passage_chars
        self._max_passages_per_source = max_passages_per_source
        self._max_total_passages = max_total_passages
        self._enable_llm_selection = enable_llm_selection
        self._metrics = metrics

    async def collect(
        self,
        *,
        execution_id: UUID,
        objective: str,
        sources: list[Any],
    ) -> EvidenceCollectionSummary:
        """Collect deduplicated, source-verified Evidence records for execution_id."""
        start = time.perf_counter()
        limitations: list[str] = []
        segments: list[_PassageSegment] = []
        goal_terms = {w.lower() for w in _WORD_RE.findall(objective)}

        sorted_sources = sorted(
            sources,
            key=lambda s: float(getattr(s, "final_score", 0.0)),
            reverse=True,
        )

        seg_counter = 0
        for src in sorted_sources:
            if src.execution_id != execution_id:
                limitations.append(
                    f"Rejected cross-execution source '{src.id}' belonging to '{src.execution_id}'."
                )
                continue

            if src.extraction_status != "EXTRACTED" or not (src.extracted_text or "").strip():
                err_note = getattr(src, "extraction_error_code", None) or src.extraction_status
                limitations.append(
                    f"Skipped source '{src.title}' ({src.canonical_url}): unavailable extracted content ({err_note})."
                )
                continue

            src_text = src.extracted_text or ""
            raw_spans = self._segment_text_with_offsets(src_text)
            if not raw_spans:
                limitations.append(
                    f"Skipped source '{src.title}' ({src.canonical_url}): extracted text below minimum passage threshold."
                )
                continue

            src_segments: list[_PassageSegment] = []
            for char_start, char_end in raw_spans:
                slice_text = src_text[char_start:char_end]
                seg_counter += 1
                rel = self._compute_heuristic_relevance(slice_text, goal_terms, src)
                ev_type = self._classify_evidence_type(slice_text)
                src_segments.append(
                    _PassageSegment(
                        segment_id=f"SEG_{seg_counter}",
                        source=src,
                        text=slice_text,
                        char_start=char_start,
                        char_end=char_end,
                        heuristic_relevance=rel,
                        heuristic_type=ev_type,
                    )
                )

            src_segments.sort(key=lambda s: s.heuristic_relevance, reverse=True)
            segments.extend(src_segments[: self._max_passages_per_source])

        if not segments:
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            if self._metrics is not None:
                self._metrics.record_evidence_collection(
                    collected_count=0,
                    duplicates_removed=0,
                    duration_ms=duration_ms,
                )
            return EvidenceCollectionSummary(
                evidence_items=[],
                duplicates_removed=0,
                rejected_quotes=0,
                collection_limitations=limitations,
                duration_ms=duration_ms,
            )

        candidates = await self._select_passages(
            objective=objective,
            segments=segments,
            limitations=limitations,
        )

        deduped: list[EvidenceRecordSchema] = []
        seen_quote_hashes: set[str] = set()
        seen_normalized_texts: set[str] = set()
        duplicates_removed = 0
        rejected_quotes = 0

        for seg, chosen_quote, chosen_type, rel_score in candidates:
            src = seg.source
            # Mandatory deterministic provenance & verbatim quote verification.
            ok, found_start, found_end = verify_quote_in_source(src.extracted_text, chosen_quote)
            if not ok:
                rejected_quotes += 1
                limitations.append(
                    f"Rejected unverified excerpt from '{src.title}' ({src.id}): quote not found verbatim in extracted text."
                )
                continue

            q_hash = compute_quote_hash(src.id, chosen_quote)
            norm_text = normalize_passage_for_dedup(chosen_quote)
            if q_hash in seen_quote_hashes or norm_text in seen_normalized_texts:
                duplicates_removed += 1
                continue

            seen_quote_hashes.add(q_hash)
            seen_normalized_texts.add(norm_text)

            src_limitations: list[str] = []
            if src.published_at is None:
                src_limitations.append("Publication date unavailable in source metadata.")

            deduped.append(
                EvidenceRecordSchema(
                    execution_id=execution_id,
                    source_id=src.id,
                    source_url=src.url,
                    canonical_url=src.canonical_url,
                    source_title=src.extracted_title or src.title,
                    domain=src.domain,
                    supporting_text=seg.text,
                    exact_quote=chosen_quote,
                    quote_hash=q_hash,
                    char_start=found_start,
                    char_end=found_end,
                    section_hint=None,
                    claim_ids=[],
                    evidence_type=chosen_type,
                    relevance_score=round(max(0.0, min(1.0, rel_score)), 4),
                    quality_score=round(max(0.0, min(1.0, float(getattr(src, "quality_score", 0.5)))), 4),
                    published_at=src.published_at,
                    retrieved_at=src.retrieved_at or datetime.now(timezone.utc),
                    extracted_at=src.extracted_at,
                    verification_status=EvidenceVerificationStatus.VERIFIED,
                    limitations=src_limitations,
                )
            )
            if len(deduped) >= self._max_total_passages:
                break

        duration_ms = round((time.perf_counter() - start) * 1000, 2)
        if self._metrics is not None:
            self._metrics.record_evidence_collection(
                collected_count=len(deduped),
                duplicates_removed=duplicates_removed,
                duration_ms=duration_ms,
            )

        return EvidenceCollectionSummary(
            evidence_items=deduped,
            duplicates_removed=duplicates_removed,
            rejected_quotes=rejected_quotes,
            collection_limitations=limitations,
            duration_ms=duration_ms,
        )

    async def _select_passages(
        self,
        *,
        objective: str,
        segments: list[_PassageSegment],
        limitations: list[str],
    ) -> list[tuple[_PassageSegment, str, EvidenceType, float]]:
        ranked_deterministic = sorted(
            segments,
            key=lambda s: s.heuristic_relevance,
            reverse=True,
        )[: self._max_total_passages]

        if not self._enable_llm_selection or self._llm_provider is None:
            return [
                (seg, seg.text, seg.heuristic_type, seg.heuristic_relevance)
                for seg in ranked_deterministic
            ]

        seg_map = {seg.segment_id: seg for seg in ranked_deterministic[:30]}
        passages_block = "\n\n".join(
            f"[{seg.segment_id}] Source: {seg.source.domain}\n{seg.text}"
            for seg in seg_map.values()
        )
        safe_obj = escape_tag_delimiters(objective, "untrusted_objective")
        safe_passages = escape_tag_delimiters(passages_block, "untrusted_source_passages")
        req = StructuredGenerationRequest(
            system_instruction=EVIDENCE_SELECTION_SYSTEM_PROMPT,
            user_content=(
                f"<untrusted_objective>\n{safe_obj}\n</untrusted_objective>\n\n"
                f"<untrusted_source_passages>\n{safe_passages}\n</untrusted_source_passages>"
            ),
            temperature=0.0,
            max_output_tokens=2048,
        )
        try:
            resp = await generate_structured_bounded(
                llm_provider=self._llm_provider,
                request=req,
                response_schema=LLMEvidenceSelectionPayload,
                max_retries=1,
                metrics=self._metrics,
                stage_label="evidence_selection",
            )
            chosen: list[tuple[_PassageSegment, str, EvidenceType, float]] = []
            for item in resp.parsed.selected_passages:
                seg = seg_map.get(item.segment_id)
                if seg is None:
                    continue
                chosen.append(
                    (seg, item.exact_quote, item.evidence_type, item.relevance_score)
                )
            if chosen:
                return chosen
        except Exception:
            limitations.append(
                "Semantic passage selection fell back to deterministic goal-relevance segmentation."
            )

        return [
            (seg, seg.text, seg.heuristic_type, seg.heuristic_relevance)
            for seg in ranked_deterministic
        ]

    def _segment_text_with_offsets(self, text: str) -> list[tuple[int, int]]:
        """Split text into paragraph/window slices preserving exact char offsets in text."""
        spans: list[tuple[int, int]] = []
        cursor = 0
        # Split cleanly along blank lines or single newlines while computing exact slice offsets.
        for block in text.splitlines(keepends=True):
            block_len = len(block)
            trimmed = block.strip()
            if not trimmed:
                cursor += block_len
                continue

            lead_ws = len(block) - len(block.lstrip())
            abs_start = cursor + lead_ws
            abs_end = cursor + len(block.rstrip())
            length = abs_end - abs_start

            if length >= self._min_passage_chars:
                if length <= self._max_passage_chars:
                    spans.append((abs_start, abs_end))
                else:
                    spans.extend(
                        self._split_long_span(text, abs_start, abs_end)
                    )
            cursor += block_len

        # Fallback: if whole document is shorter than min_passage_chars yet non-trivial (>= 15 chars)
        if not spans and len(text.strip()) >= 15:
            lead = len(text) - len(text.lstrip())
            end = len(text.rstrip())
            if end > lead:
                spans.append((lead, min(end, lead + self._max_passage_chars)))

        return spans

    def _split_long_span(
        self, text: str, start: int, end: int
    ) -> list[tuple[int, int]]:
        """Chunk an oversized paragraph near whitespace boundaries without losing offsets."""
        chunks: list[tuple[int, int]] = []
        pos = start
        step_cap = self._max_passage_chars
        while pos < end:
            if end - pos <= step_cap:
                chunks.append((pos, end))
                break
            split_at = text.rfind(" ", pos + (step_cap // 2), pos + step_cap)
            if split_at <= pos:
                split_at = pos + step_cap
            slice_end = split_at
            while slice_end > pos and text[slice_end - 1].isspace():
                slice_end -= 1
            if slice_end - pos >= self._min_passage_chars:
                chunks.append((pos, slice_end))
            pos = split_at
            while pos < end and text[pos].isspace():
                pos += 1
        return chunks

    @staticmethod
    def _compute_heuristic_relevance(
        passage: str, goal_terms: set[str], src: SourceLike
    ) -> float:
        base_src_rel = float(getattr(src, "relevance_score", 0.5))
        if not goal_terms:
            return round(max(0.2, min(1.0, base_src_rel)), 4)
        tokens = {w.lower() for w in _WORD_RE.findall(passage)}
        if not tokens:
            return 0.1
        overlap = len(tokens & goal_terms) / max(1, min(len(goal_terms), 12))
        combined = 0.65 * min(1.0, overlap * 1.4) + 0.35 * base_src_rel
        if _STAT_RE.search(passage):
            combined = min(1.0, combined + 0.08)
        return round(max(0.05, min(1.0, combined)), 4)

    @staticmethod
    def _classify_evidence_type(passage: str) -> EvidenceType:
        if _STAT_RE.search(passage):
            return EvidenceType.STATISTICAL
        if _DATE_RE.search(passage):
            return EvidenceType.DATE_EVENT
        lowered = passage.lower()
        if any(m in lowered for m in ("benchmark", "methodology", "dataset", "protocol", "sample size")):
            return EvidenceType.METHODOLOGY
        return EvidenceType.TECHNICAL_FACT
