"""CoverageAnalyzer computing precise claim-support, citation, and conflict coverage metrics."""

from typing import Any

from app.evidence.schemas import (
    CitationValidationSummary,
    ClaimEvidenceLinkSchema,
    ClaimRelationStance,
    ClaimSupportStatus,
    ConflictResolutionStatus,
    CoverageMetricsSummary,
    EvidenceRecordSchema,
    EvidenceVerificationStatus,
    ResearchClaimSchema,
    ResearchConflictSchema,
)


class CoverageAnalyzer:
    """Computes transparent quantitative coverage metrics while handling zero claims safely."""

    def analyze(
        self,
        *,
        sources: list[Any],
        evidence_items: list[EvidenceRecordSchema],
        duplicates_removed: int,
        claims: list[ResearchClaimSchema],
        claim_links: list[ClaimEvidenceLinkSchema],
        citation_summary: CitationValidationSummary,
        conflicts: list[ResearchConflictSchema],
    ) -> CoverageMetricsSummary:
        total_sources = len(sources)
        extracted_sources = sum(
            1 for s in sources if getattr(s, "extraction_status", "") == "EXTRACTED"
        )
        failed_extraction = sum(
            1 for s in sources if getattr(s, "extraction_status", "") == "FAILED"
        )

        verified_evidence_ids = {
            ev.evidence_id
            for ev in evidence_items
            if ev.verification_status == EvidenceVerificationStatus.VERIFIED
        }

        supported_claims = sum(
            1 for c in claims if c.support_status == ClaimSupportStatus.SUPPORTED
        )
        partially_supported = sum(
            1 for c in claims if c.support_status == ClaimSupportStatus.PARTIALLY_SUPPORTED
        )
        unsupported = sum(
            1 for c in claims if c.support_status == ClaimSupportStatus.UNSUPPORTED
        )
        contradicted = sum(
            1 for c in claims if c.support_status == ClaimSupportStatus.CONTRADICTED
        )
        insufficient = sum(
            1 for c in claims if c.support_status == ClaimSupportStatus.INSUFFICIENT_EVIDENCE
        )

        valid_supporting_claims = {
            link.claim_id
            for link in claim_links
            if link.evidence_id in verified_evidence_ids
            and link.stance
            in {ClaimRelationStance.SUPPORTS, ClaimRelationStance.PARTIALLY_SUPPORTS}
        }
        total_claims = len(claims)
        coverage_pct = (
            round((len(valid_supporting_claims) / total_claims) * 100.0, 2)
            if total_claims > 0
            else 0.0
        )

        avg_quality = (
            round(
                sum(ev.quality_score for ev in evidence_items) / len(evidence_items),
                4,
            )
            if evidence_items
            else 0.0
        )

        unresolved_conflicts = sum(
            1
            for cf in conflicts
            if cf.resolution_status == ConflictResolutionStatus.UNRESOLVED
        )

        return CoverageMetricsSummary(
            total_sources=total_sources,
            extracted_sources=extracted_sources,
            failed_extraction_sources=failed_extraction,
            total_evidence_passages=len(evidence_items),
            verified_evidence_passages=len(verified_evidence_ids),
            duplicate_evidence_removed=duplicates_removed,
            total_claims=total_claims,
            supported_claims=supported_claims,
            partially_supported_claims=partially_supported,
            unsupported_claims=unsupported,
            contradicted_claims=contradicted,
            insufficient_evidence_claims=insufficient,
            valid_citations=citation_summary.valid_count,
            invalid_citations=citation_summary.invalid_count,
            potential_conflicts=len(conflicts),
            unresolved_conflicts=unresolved_conflicts,
            evidence_coverage_pct=coverage_pct,
            average_evidence_quality=avg_quality,
        )
