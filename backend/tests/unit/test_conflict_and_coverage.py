"""Unit tests for Phase 5 ConflictDetector, EvidenceQualityAssessor, and CoverageAnalyzer."""

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from app.evidence import (
    CitationValidationSummary,
    ClaimEvidenceLinkSchema,
    ClaimRelationStance,
    ClaimSupportStatus,
    ConflictCategory,
    ConflictDetector,
    ConflictResolutionStatus,
    CoverageAnalyzer,
    EvidenceQualityAssessor,
    EvidenceRecordSchema,
    EvidenceType,
    ResearchClaimSchema,
)


def _ev(
    exec_id,
    *,
    domain: str,
    quote: str,
    published_at: datetime | None = datetime(2026, 2, 1, tzinfo=timezone.utc),
    quality_score: float = 0.85,
) -> EvidenceRecordSchema:
    return EvidenceRecordSchema(
        evidence_id=uuid4(),
        execution_id=exec_id,
        source_id=uuid4(),
        source_url=f"https://{domain}/post",
        canonical_url=f"https://{domain}/post",
        source_title=f"{domain} Study",
        domain=domain,
        supporting_text=quote,
        exact_quote=quote,
        quote_hash=f"{domain}:{hash(quote)}",
        evidence_type=EvidenceType.STATISTICAL,
        relevance_score=0.90,
        quality_score=quality_score,
        published_at=published_at,
        retrieved_at=datetime(2026, 3, 1, tzinfo=timezone.utc),
    )


@pytest.mark.asyncio
async def test_conflict_detector_distinguishes_units_dates_methods_and_direct_contradictions() -> None:
    exec_id = uuid4()
    detector = ConflictDetector(llm_provider=None, enable_llm_analysis=False)

    # 1. Equivalent normalized units (500 ms == 0.5 seconds) -> NO false contradiction!
    ev_ms = _ev(exec_id, domain="a.org", quote="Async gateway average response latency measured 500 ms.")
    ev_s = _ev(exec_id, domain="b.org", quote="Async gateway average response latency measured 0.5 seconds.")
    no_conflict = await detector.detect_conflicts(
        execution_id=exec_id, claims=[], claim_links=[], evidence_items=[ev_ms, ev_s]
    )
    assert no_conflict == []

    # 2. Different dates explain difference -> DATE_DISAGREEMENT (CONTEXTUALLY_EXPLAINED)
    ev_2023 = _ev(
        exec_id,
        domain="old.org",
        quote="Enterprise database adoption share stood at 18 % according to survey results.",
        published_at=datetime(2023, 5, 1, tzinfo=timezone.utc),
    )
    ev_2026 = _ev(
        exec_id,
        domain="new.org",
        quote="Enterprise database adoption share climbed to 64 % according to survey results.",
        published_at=datetime(2026, 2, 1, tzinfo=timezone.utc),
    )
    date_conflicts = await detector.detect_conflicts(
        execution_id=exec_id, claims=[], claim_links=[], evidence_items=[ev_2023, ev_2026]
    )
    assert len(date_conflicts) == 1
    assert date_conflicts[0].conflict_category == ConflictCategory.DATE_DISAGREEMENT
    assert date_conflicts[0].resolution_status == ConflictResolutionStatus.CONTEXTUALLY_EXPLAINED

    # 3. Incompatible units -> DEFINITIONAL_DIFFERENCE
    ev_rps = _ev(exec_id, domain="bench1.org", quote="Web framework HTTP throughput benchmark measured 14000 rps.")
    ev_lat = _ev(exec_id, domain="bench2.org", quote="Web framework HTTP tail benchmark measured 12 ms.")
    unit_conflicts = await detector.detect_conflicts(
        execution_id=exec_id, claims=[], claim_links=[], evidence_items=[ev_rps, ev_lat]
    )
    assert len(unit_conflicts) == 1
    assert unit_conflicts[0].conflict_category == ConflictCategory.DEFINITIONAL_DIFFERENCE

    # 4. Different methodologies -> METHODOLOGICAL_DIFFERENCE
    ev_syn = _ev(
        exec_id,
        domain="m1.org",
        quote="API latency test reported 8 ms using synthetic microbenchmark harness.",
    )
    ev_prod = _ev(
        exec_id,
        domain="m2.org",
        quote="API latency test reported 95 ms under production trace workload.",
    )
    method_conflicts = await detector.detect_conflicts(
        execution_id=exec_id, claims=[], claim_links=[], evidence_items=[ev_syn, ev_prod]
    )
    assert len(method_conflicts) == 1
    assert method_conflicts[0].conflict_category == ConflictCategory.METHODOLOGICAL_DIFFERENCE

    # 5. Same units, same date, genuinely diverging numbers -> NUMERICAL_DISAGREEMENT (UNRESOLVED)
    ev_n1 = _ev(exec_id, domain="x1.org", quote="Async queue overhead cost measured 120 ms in baseline workers.")
    ev_n2 = _ev(exec_id, domain="x2.org", quote="Async queue overhead cost measured 850 ms in baseline workers.")
    num_conflicts = await detector.detect_conflicts(
        execution_id=exec_id, claims=[], claim_links=[], evidence_items=[ev_n1, ev_n2]
    )
    assert len(num_conflicts) == 1
    assert num_conflicts[0].conflict_category == ConflictCategory.NUMERICAL_DISAGREEMENT
    assert num_conflicts[0].resolution_status == ConflictResolutionStatus.UNRESOLVED

    # 6. Direct claim stance contradiction preserving dissenting side -> DIRECT_CONTRADICTION
    claim = ResearchClaimSchema(
        execution_id=exec_id,
        claim_text="Zero-copy pooling improves memory footprint.",
        support_status=ClaimSupportStatus.CONTRADICTED,
    )
    links = [
        ClaimEvidenceLinkSchema(
            execution_id=exec_id,
            claim_id=claim.claim_id,
            evidence_id=ev_ms.evidence_id,
            source_id=ev_ms.source_id,
            stance=ClaimRelationStance.SUPPORTS,
            relevance_score=0.9,
            rationale_summary="Supports",
        ),
        ClaimEvidenceLinkSchema(
            execution_id=exec_id,
            claim_id=claim.claim_id,
            evidence_id=ev_s.evidence_id,
            source_id=ev_s.source_id,
            stance=ClaimRelationStance.CONTRADICTS,
            relevance_score=0.88,
            rationale_summary="Contradicts",
        ),
    ]
    direct = await detector.detect_conflicts(
        execution_id=exec_id,
        claims=[claim],
        claim_links=links,
        evidence_items=[ev_ms, ev_s],
    )
    assert len(direct) == 1
    assert direct[0].conflict_category == ConflictCategory.DIRECT_CONTRADICTION
    assert direct[0].resolution_status == ConflictResolutionStatus.UNRESOLVED
    assert claim.conflict_status == "CONFLICTING"


def test_quality_assessor_and_coverage_analyzer_handle_corroboration_and_zero_claims() -> None:
    exec_id = uuid4()
    ev1 = _ev(exec_id, domain="docs.python.org", quote="Official specification details asyncio TaskGroup.", quality_score=0.9)
    ev2 = _ev(exec_id, domain="peps.python.org", quote="PEP 654 documents TaskGroup exception groups.", quality_score=0.9)
    c1 = ResearchClaimSchema(
        execution_id=exec_id,
        claim_text="TaskGroup manages structured concurrency.",
        evidence_ids=[ev1.evidence_id, ev2.evidence_id],
        support_status=ClaimSupportStatus.SUPPORTED,
    )
    c2 = ResearchClaimSchema(
        execution_id=exec_id,
        claim_text="Unsupported claim.",
        evidence_ids=[],
        support_status=ClaimSupportStatus.UNSUPPORTED,
    )
    ev1.claim_ids = [c1.claim_id]
    ev2.claim_ids = [c1.claim_id]

    links = [
        ClaimEvidenceLinkSchema(
            execution_id=exec_id,
            claim_id=c1.claim_id,
            evidence_id=ev1.evidence_id,
            source_id=ev1.source_id,
            stance=ClaimRelationStance.SUPPORTS,
            relevance_score=0.9,
            rationale_summary="Supports",
        ),
        ClaimEvidenceLinkSchema(
            execution_id=exec_id,
            claim_id=c1.claim_id,
            evidence_id=ev2.evidence_id,
            source_id=ev2.source_id,
            stance=ClaimRelationStance.SUPPORTS,
            relevance_score=0.9,
            rationale_summary="Corroborates",
        ),
    ]

    assessor = EvidenceQualityAssessor()
    signals = assessor.assess(evidence_items=[ev1, ev2], claim_links=links)
    assert len(signals) == 2
    assert signals[0].corroboration_domains == 2

    analyzer = CoverageAnalyzer()
    cov = analyzer.analyze(
        sources=[],
        evidence_items=[ev1, ev2],
        duplicates_removed=1,
        claims=[c1, c2],
        claim_links=links,
        citation_summary=CitationValidationSummary(total_checked=2, valid_count=2, invalid_count=0, all_valid=True),
        conflicts=[],
    )
    assert cov.evidence_coverage_pct == 50.0
    assert cov.supported_claims == 1
    assert cov.unsupported_claims == 1

    # Zero claims safe division check
    empty_cov = analyzer.analyze(
        sources=[],
        evidence_items=[],
        duplicates_removed=0,
        claims=[],
        claim_links=[],
        citation_summary=CitationValidationSummary(),
        conflicts=[],
    )
    assert empty_cov.evidence_coverage_pct == 0.0
