"""ConflictDetector preserving disagreements across contexts, units, dates, and methods."""

from collections import defaultdict
from dataclasses import dataclass
import re
from uuid import UUID

from app.evidence._llm_caller import generate_structured_bounded
from app.evidence.prompts import (
    CONFLICT_ANALYSIS_SYSTEM_PROMPT,
    escape_tag_delimiters,
)
from app.evidence.schemas import (
    ClaimEvidenceLinkSchema,
    ClaimRelationStance,
    ConflictCategory,
    ConflictResolutionStatus,
    ConflictSeverity,
    EvidenceRecordSchema,
    LLMConflictAnalysisPayload,
    ResearchClaimSchema,
    ResearchConflictSchema,
)
from app.llm.base import LLMProvider
from app.llm.schemas import StructuredGenerationRequest
from app.observability.metrics import MetricsRecorder

_NUM_UNIT_RE = re.compile(
    r"(?P<value>\d+(?:,\d{3})*(?:\.\d+)?)\s*(?P<unit>%|(?:percent|ms|millisecond(?:s)?|s|sec|second(?:s)?|rps|req/s|gb|mb|kb|million|billion)\b)?",
    re.IGNORECASE,
)
_YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")
_METHODOLOGY_KEYWORDS = (
    "microbenchmark",
    "synthetic",
    "production",
    "simulation",
    "survey",
    "randomized",
    "p99",
    "p95",
    "median",
    "average",
    "mean",
)
_STOPWORDS = frozenset(
    {"the", "and", "for", "with", "that", "this", "from", "into", "about", "across"}
)


@dataclass(frozen=True, slots=True)
class _NormalizedMetric:
    canonical_kind: str  # time_ms | ratio_pct | size_mb | throughput_rps | count | unknown
    value: float
    raw_unit: str


def _normalize_numeric(raw_value: str, raw_unit: str | None) -> _NormalizedMetric | None:
    try:
        num = float(raw_value.replace(",", ""))
    except ValueError:
        return None
    unit = (raw_unit or "").strip().lower()
    if unit in {"ms", "millisecond", "milliseconds"}:
        return _NormalizedMetric("time_ms", num, "ms")
    if unit in {"s", "sec", "second", "seconds"}:
        return _NormalizedMetric("time_ms", num * 1000.0, "s")
    if unit in {"%", "percent"}:
        return _NormalizedMetric("ratio_pct", num, "%")
    if unit in {"kb"}:
        return _NormalizedMetric("size_mb", num / 1024.0, "kb")
    if unit in {"mb"}:
        return _NormalizedMetric("size_mb", num, "mb")
    if unit in {"gb"}:
        return _NormalizedMetric("size_mb", num * 1024.0, "gb")
    if unit in {"rps", "req/s"}:
        return _NormalizedMetric("throughput_rps", num, "rps")
    if unit in {"million"}:
        return _NormalizedMetric("scale_count", num * 1_000_000.0, "million")
    if unit in {"billion"}:
        return _NormalizedMetric("scale_count", num * 1_000_000_000.0, "billion")
    return _NormalizedMetric("bare", num, "")


def _non_year_metrics(text: str) -> list[_NormalizedMetric]:
    results: list[_NormalizedMetric] = []
    for match in _NUM_UNIT_RE.finditer(text):
        raw_val = match.group("value")
        raw_unit = match.group("unit")
        if not raw_unit and re.fullmatch(r"(?:19|20)\d{2}", raw_val):
            continue
        parsed = _normalize_numeric(raw_val, raw_unit)
        if parsed is not None:
            results.append(parsed)
    return results


def _keywords(text: str) -> set[str]:
    return {
        tok.lower()
        for tok in re.findall(r"[A-Za-z]{3,}", text)
        if tok.lower() not in _STOPWORDS
    }


def _methodology_markers(text: str) -> set[str]:
    lowered = text.lower()
    return {kw for kw in _METHODOLOGY_KEYWORDS if kw in lowered}


class ConflictDetector:
    """Detects direct contradictions and contextual/unit/date/method disagreements without erasing dissent."""

    def __init__(
        self,
        *,
        llm_provider: LLMProvider | None = None,
        enable_llm_analysis: bool = True,
        metrics: MetricsRecorder | None = None,
    ) -> None:
        self._llm_provider = llm_provider
        self._enable_llm_analysis = enable_llm_analysis
        self._metrics = metrics

    async def detect_conflicts(
        self,
        *,
        execution_id: UUID,
        claims: list[ResearchClaimSchema],
        claim_links: list[ClaimEvidenceLinkSchema],
        evidence_items: list[EvidenceRecordSchema],
    ) -> list[ResearchConflictSchema]:
        """Identify conflicts deterministically and enrich via bounded validated Gemini analysis."""
        conflicts: list[ResearchConflictSchema] = []
        seen_signatures: set[tuple[frozenset[UUID], ConflictCategory]] = set()
        ev_by_id = {ev.evidence_id: ev for ev in evidence_items if ev.execution_id == execution_id}
        claim_by_id = {c.claim_id: c for c in claims if c.execution_id == execution_id}

        # 1. Explicit stance contradictions from ClaimEvidence links
        links_by_claim: dict[UUID, list[ClaimEvidenceLinkSchema]] = defaultdict(list)
        for link in claim_links:
            links_by_claim[link.claim_id].append(link)

        for cid, clinks in links_by_claim.items():
            supports = [
                l.evidence_id
                for l in clinks
                if l.stance in {ClaimRelationStance.SUPPORTS, ClaimRelationStance.PARTIALLY_SUPPORTS}
                and l.evidence_id in ev_by_id
            ]
            contradicts = [
                l.evidence_id
                for l in clinks
                if l.stance == ClaimRelationStance.CONTRADICTS and l.evidence_id in ev_by_id
            ]
            if supports and contradicts:
                sig = (frozenset(supports + contradicts), ConflictCategory.DIRECT_CONTRADICTION)
                seen_signatures.add(sig)
                claim_obj = claim_by_id.get(cid)
                c_text = claim_obj.claim_text[:180] if claim_obj else str(cid)
                conflicts.append(
                    ResearchConflictSchema(
                        execution_id=execution_id,
                        claim_ids=[cid],
                        side_a_evidence_ids=supports,
                        side_b_evidence_ids=contradicts,
                        conflict_category=ConflictCategory.DIRECT_CONTRADICTION,
                        description=(
                            f"Retrieved sources diverge on claim '{c_text}': supporting and contradicting evidence found."
                        ),
                        severity=ConflictSeverity.HIGH,
                        resolution_status=ConflictResolutionStatus.UNRESOLVED,
                        resolution_notes="Both supporting and dissenting evidence preserved.",
                    )
                )

        # 2. Pairwise deterministic numeric/unit/date/methodology analysis across distinct sources
        ev_list = list(ev_by_id.values())
        for i in range(len(ev_list)):
            for j in range(i + 1, len(ev_list)):
                ev_a = ev_list[i]
                ev_b = ev_list[j]
                if ev_a.source_id == ev_b.source_id:
                    continue

                detected = self._compare_evidence_pair(execution_id, ev_a, ev_b)
                if detected is None:
                    continue
                sig = (frozenset([ev_a.evidence_id, ev_b.evidence_id]), detected.conflict_category)
                # Avoid duplicating an already captured direct contradiction on exact pair
                if any(
                    sig[0] <= existing_sig[0] and existing_sig[1] == ConflictCategory.DIRECT_CONTRADICTION
                    for existing_sig in seen_signatures
                ):
                    continue
                if sig not in seen_signatures:
                    seen_signatures.add(sig)
                    conflicts.append(detected)

        # 3. Optional Gemini semantic conflict detection with strict ID validation
        if self._enable_llm_analysis and self._llm_provider is not None and len(ev_list) >= 2:
            llm_conflicts = await self._detect_via_llm(
                execution_id=execution_id,
                claims=list(claim_by_id.values()),
                ev_by_id=ev_by_id,
                claim_by_id=claim_by_id,
            )
            for item in llm_conflicts:
                pair_set = frozenset(item.side_a_evidence_ids + item.side_b_evidence_ids)
                sig = (pair_set, item.conflict_category)
                if sig not in seen_signatures:
                    seen_signatures.add(sig)
                    conflicts.append(item)

        # Propagate conflict status onto affected claims cleanly.
        for conflict in conflicts:
            for cid in conflict.claim_ids:
                claim_obj = claim_by_id.get(cid)
                if claim_obj is None:
                    continue
                if conflict.resolution_status == ConflictResolutionStatus.UNRESOLVED:
                    claim_obj.conflict_status = "CONFLICTING"
                elif claim_obj.conflict_status == "NONE":
                    claim_obj.conflict_status = "POTENTIAL_CONFLICT"

        return conflicts

    def _compare_evidence_pair(
        self,
        execution_id: UUID,
        ev_a: EvidenceRecordSchema,
        ev_b: EvidenceRecordSchema,
    ) -> ResearchConflictSchema | None:
        shared_terms = _keywords(ev_a.exact_quote) & _keywords(ev_b.exact_quote)
        if len(shared_terms) < 2:
            return None

        nums_a = _non_year_metrics(ev_a.exact_quote)
        nums_b = _non_year_metrics(ev_b.exact_quote)
        if not nums_a or not nums_b:
            return None

        years_a = set(_YEAR_RE.findall(ev_a.exact_quote))
        years_b = set(_YEAR_RE.findall(ev_b.exact_quote))
        if ev_a.published_at:
            years_a.add(str(ev_a.published_at.year))
        if ev_b.published_at:
            years_b.add(str(ev_b.published_at.year))

        meth_a = _methodology_markers(ev_a.exact_quote)
        meth_b = _methodology_markers(ev_b.exact_quote)

        # Look for comparable normalized metrics first
        for ma in nums_a:
            for mb in nums_b:
                if ma.canonical_kind != "bare" and mb.canonical_kind != "bare":
                    # Incompatible units (e.g. throughput RPS vs latency ms)
                    if ma.canonical_kind != mb.canonical_kind:
                        shared_claims = list(set(ev_a.claim_ids) | set(ev_b.claim_ids))
                        return ResearchConflictSchema(
                            execution_id=execution_id,
                            claim_ids=shared_claims,
                            side_a_evidence_ids=[ev_a.evidence_id],
                            side_b_evidence_ids=[ev_b.evidence_id],
                            conflict_category=ConflictCategory.DEFINITIONAL_DIFFERENCE,
                            description=(
                                f"Sources '{ev_a.domain}' and '{ev_b.domain}' report figures in incompatible units "
                                f"({ma.raw_unit} vs {mb.raw_unit}); metrics are not directly comparable."
                            ),
                            severity=ConflictSeverity.LOW,
                            resolution_status=ConflictResolutionStatus.CONTEXTUALLY_EXPLAINED,
                            resolution_notes="Preserve distinct measurement units rather than assuming contradiction.",
                        )

                    # Equivalent after unit conversion (e.g. 500ms vs 0.5s) -> NO conflict!
                    denom = max(1e-9, abs(ma.value), abs(mb.value))
                    rel_diff = abs(ma.value - mb.value) / denom
                    if rel_diff <= 0.02:
                        continue

                    shared_claims = list(set(ev_a.claim_ids) | set(ev_b.claim_ids))
                    # Check if different years/dates explain variance
                    if years_a and years_b and not (years_a & years_b):
                        return ResearchConflictSchema(
                            execution_id=execution_id,
                            claim_ids=shared_claims,
                            side_a_evidence_ids=[ev_a.evidence_id],
                            side_b_evidence_ids=[ev_b.evidence_id],
                            conflict_category=ConflictCategory.DATE_DISAGREEMENT,
                            description=(
                                f"Values differ across periods ({sorted(years_a)} vs {sorted(years_b)}) "
                                f"for topics {', '.join(sorted(shared_terms)[:3])}."
                            ),
                            severity=ConflictSeverity.LOW,
                            resolution_status=ConflictResolutionStatus.CONTEXTUALLY_EXPLAINED,
                            resolution_notes="Temporal/version difference between observations.",
                        )

                    # Check if different benchmark/measurement methodologies explain variance
                    if meth_a and meth_b and meth_a != meth_b:
                        return ResearchConflictSchema(
                            execution_id=execution_id,
                            claim_ids=shared_claims,
                            side_a_evidence_ids=[ev_a.evidence_id],
                            side_b_evidence_ids=[ev_b.evidence_id],
                            conflict_category=ConflictCategory.METHODOLOGICAL_DIFFERENCE,
                            description=(
                                f"Reported measurements differ alongside distinct methodologies "
                                f"({', '.join(sorted(meth_a))} vs {', '.join(sorted(meth_b))})."
                            ),
                            severity=ConflictSeverity.MEDIUM,
                            resolution_status=ConflictResolutionStatus.CONTEXTUALLY_EXPLAINED,
                            resolution_notes="Methodological divergence explains variance.",
                        )

                    # Genuine numerical disagreement on compatible unit/period!
                    return ResearchConflictSchema(
                        execution_id=execution_id,
                        claim_ids=shared_claims,
                        side_a_evidence_ids=[ev_a.evidence_id],
                        side_b_evidence_ids=[ev_b.evidence_id],
                        conflict_category=ConflictCategory.NUMERICAL_DISAGREEMENT,
                        description=(
                            f"Numerical disagreement between {ev_a.domain} ({ma.value:g} normalized {ma.canonical_kind}) "
                            f"and {ev_b.domain} ({mb.value:g} normalized {mb.canonical_kind}) on overlapping topic."
                        ),
                        severity=ConflictSeverity.HIGH if rel_diff >= 0.30 else ConflictSeverity.MEDIUM,
                        resolution_status=ConflictResolutionStatus.UNRESOLVED,
                        resolution_notes="Compatible units disagree without temporal or methodological reconciliation.",
                    )

        return None

    async def _detect_via_llm(
        self,
        *,
        execution_id: UUID,
        claims: list[ResearchClaimSchema],
        ev_by_id: dict[UUID, EvidenceRecordSchema],
        claim_by_id: dict[UUID, ResearchClaimSchema],
    ) -> list[ResearchConflictSchema]:
        alias_ev: dict[str, UUID] = {}
        ev_lines: list[str] = []
        for idx, ev in enumerate(ev_by_id.values(), start=1):
            alias = f"EV_{idx}"
            alias_ev[alias] = ev.evidence_id
            pub = ev.published_at.date().isoformat() if ev.published_at else "unknown"
            ev_lines.append(
                f"[{alias}] domain={ev.domain} published={pub} quote={ev.exact_quote[:450]}"
            )

        alias_cl: dict[str, UUID] = {}
        cl_lines: list[str] = []
        for idx, claim in enumerate(claims, start=1):
            alias = f"CL_{idx}"
            alias_cl[alias] = claim.claim_id
            cl_lines.append(f"[{alias}] {claim.claim_text}")

        safe_payload = escape_tag_delimiters(
            "CLAIMS:\n" + "\n".join(cl_lines) + "\n\nEVIDENCE:\n" + "\n".join(ev_lines),
            "untrusted_evidence_data",
        )
        req = StructuredGenerationRequest(
            system_instruction=CONFLICT_ANALYSIS_SYSTEM_PROMPT,
            user_content=f"<untrusted_evidence_data>\n{safe_payload}\n</untrusted_evidence_data>",
            temperature=0.0,
            max_output_tokens=1536,
        )
        try:
            resp = await generate_structured_bounded(
                llm_provider=self._llm_provider,
                request=req,
                response_schema=LLMConflictAnalysisPayload,
                max_retries=1,
                metrics=self._metrics,
                stage_label="conflict_detection",
            )
        except Exception:
            return []

        validated: list[ResearchConflictSchema] = []
        for item in resp.parsed.conflicts:
            side_a = [
                resolved
                for ref in item.side_a_evidence_refs
                if (resolved := self._resolve_id(ref, alias_ev, ev_by_id)) is not None
            ]
            side_b = [
                resolved
                for ref in item.side_b_evidence_refs
                if (resolved := self._resolve_id(ref, alias_ev, ev_by_id)) is not None
            ]
            if not side_a or not side_b:
                # Reject LLM conflict claims whose evidence IDs fail validation!
                continue
            valid_claims = [
                cid
                for ref in item.claim_refs
                if (cid := self._resolve_id(ref, alias_cl, claim_by_id)) is not None
            ]
            validated.append(
                ResearchConflictSchema(
                    execution_id=execution_id,
                    claim_ids=valid_claims,
                    side_a_evidence_ids=side_a,
                    side_b_evidence_ids=side_b,
                    conflict_category=item.conflict_category,
                    description=item.description,
                    severity=item.severity,
                    resolution_status=item.resolution_status,
                    resolution_notes=item.resolution_notes,
                )
            )
        return validated

    @staticmethod
    def _resolve_id(raw_ref: str, alias_map: dict[str, UUID], valid_map: dict[UUID, object]) -> UUID | None:
        cleaned = raw_ref.strip()
        if cleaned in alias_map:
            return alias_map[cleaned]
        try:
            parsed = UUID(cleaned)
            return parsed if parsed in valid_map else None
        except ValueError:
            return None
