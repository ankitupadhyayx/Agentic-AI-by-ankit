"""Deterministic CitationValidator verifying source provenance, quotes, and report citations."""

from typing import Any
from uuid import UUID

from app.evidence.collector import verify_quote_in_source
from app.evidence.schemas import (
    CitationValidationItem,
    CitationValidationStatus,
    CitationValidationSummary,
    ClaimEvidenceLinkSchema,
    ClaimSupportStatus,
    EvidenceRecordSchema,
    EvidenceVerificationStatus,
    ReportStatus,
    ResearchClaimSchema,
    ResearchReportSchema,
)


class CitationValidator:
    """Deterministic validator enforcing citation, quote, provenance, and scope integrity."""

    def validate_evidence_and_claims(
        self,
        *,
        execution_id: UUID,
        sources_by_id: dict[UUID, Any],
        evidence_items: list[EvidenceRecordSchema],
        claims: list[ResearchClaimSchema],
        claim_links: list[ClaimEvidenceLinkSchema],
        pre_rejected_checks: list[CitationValidationItem] | None = None,
    ) -> CitationValidationSummary:
        """Verify evidence provenance, verbatim source quotes, and claim-evidence links."""
        results: list[CitationValidationItem] = list(pre_rejected_checks or [])
        valid_ev_ids: set[UUID] = set()
        ev_by_id: dict[UUID, EvidenceRecordSchema] = {}

        for ev in evidence_items:
            key = f"evidence:{ev.evidence_id}"
            if ev.execution_id != execution_id:
                results.append(
                    CitationValidationItem(
                        citation_key=key,
                        target_type="EVIDENCE_PASSAGE",
                        claimed_source_id=ev.source_id,
                        claimed_evidence_id=ev.evidence_id,
                        claimed_url=ev.canonical_url,
                        quoted_text=ev.exact_quote[:300],
                        status=CitationValidationStatus.CROSS_EXECUTION_REFERENCE,
                        valid=False,
                        message=(
                            f"Evidence '{ev.evidence_id}' references execution '{ev.execution_id}' instead of '{execution_id}'."
                        ),
                    )
                )
                continue

            src = sources_by_id.get(ev.source_id)
            if src is None:
                results.append(
                    CitationValidationItem(
                        citation_key=key,
                        target_type="EVIDENCE_PASSAGE",
                        claimed_source_id=ev.source_id,
                        claimed_evidence_id=ev.evidence_id,
                        claimed_url=ev.canonical_url,
                        quoted_text=ev.exact_quote[:300],
                        status=CitationValidationStatus.INVALID_SOURCE,
                        valid=False,
                        message=f"Backing source '{ev.source_id}' was not found.",
                    )
                )
                continue

            if src.execution_id != execution_id:
                results.append(
                    CitationValidationItem(
                        citation_key=key,
                        target_type="EVIDENCE_PASSAGE",
                        claimed_source_id=ev.source_id,
                        claimed_evidence_id=ev.evidence_id,
                        claimed_url=ev.canonical_url,
                        quoted_text=ev.exact_quote[:300],
                        status=CitationValidationStatus.CROSS_EXECUTION_REFERENCE,
                        valid=False,
                        message=f"Backing source '{ev.source_id}' belongs to another execution.",
                    )
                )
                continue

            if not (getattr(src, "url", "") and getattr(src, "title", "")):
                results.append(
                    CitationValidationItem(
                        citation_key=key,
                        target_type="EVIDENCE_PASSAGE",
                        claimed_source_id=ev.source_id,
                        claimed_evidence_id=ev.evidence_id,
                        claimed_url=ev.canonical_url,
                        status=CitationValidationStatus.INSUFFICIENT_METADATA,
                        valid=False,
                        message=f"Source '{ev.source_id}' lacks required URL/title metadata.",
                    )
                )
                continue

            quote_ok, _, _ = verify_quote_in_source(getattr(src, "extracted_text", None), ev.exact_quote)
            if not quote_ok:
                ev.verification_status = EvidenceVerificationStatus.QUOTE_MISMATCH
                results.append(
                    CitationValidationItem(
                        citation_key=key,
                        target_type="EVIDENCE_PASSAGE",
                        claimed_source_id=ev.source_id,
                        claimed_evidence_id=ev.evidence_id,
                        claimed_url=ev.canonical_url,
                        quoted_text=ev.exact_quote[:300],
                        status=CitationValidationStatus.QUOTE_MISMATCH,
                        valid=False,
                        message=(
                            f"Quoted excerpt in evidence '{ev.evidence_id}' does not match extracted source text."
                        ),
                    )
                )
                continue

            valid_ev_ids.add(ev.evidence_id)
            ev_by_id[ev.evidence_id] = ev
            results.append(
                CitationValidationItem(
                    citation_key=key,
                    target_type="EVIDENCE_PASSAGE",
                    claimed_source_id=ev.source_id,
                    claimed_evidence_id=ev.evidence_id,
                    claimed_url=ev.canonical_url,
                    quoted_text=ev.exact_quote[:300],
                    status=CitationValidationStatus.VALID,
                    valid=True,
                    message="Evidence passage verified against persisted source content.",
                )
            )

        claim_ids = {c.claim_id for c in claims if c.execution_id == execution_id}
        for link in claim_links:
            key = f"link:{link.claim_id}:{link.evidence_id}"
            if link.execution_id != execution_id:
                results.append(
                    CitationValidationItem(
                        citation_key=key,
                        target_type="CLAIM_LINK",
                        claimed_source_id=link.source_id,
                        claimed_evidence_id=link.evidence_id,
                        claimed_claim_id=link.claim_id,
                        status=CitationValidationStatus.CROSS_EXECUTION_REFERENCE,
                        valid=False,
                        message="Claim-evidence link crosses execution boundary.",
                    )
                )
                continue
            if link.claim_id not in claim_ids or link.evidence_id not in valid_ev_ids:
                results.append(
                    CitationValidationItem(
                        citation_key=key,
                        target_type="CLAIM_LINK",
                        claimed_source_id=link.source_id,
                        claimed_evidence_id=link.evidence_id,
                        claimed_claim_id=link.claim_id,
                        status=CitationValidationStatus.INVALID_EVIDENCE,
                        valid=False,
                        message="Claim link references an unverified or nonexistent claim/evidence ID.",
                    )
                )
                continue
            results.append(
                CitationValidationItem(
                    citation_key=key,
                    target_type="CLAIM_LINK",
                    claimed_source_id=link.source_id,
                    claimed_evidence_id=link.evidence_id,
                    claimed_claim_id=link.claim_id,
                    status=CitationValidationStatus.VALID,
                    valid=True,
                    message="Claim-evidence link verified.",
                )
            )

        return self._summarize(results)

    def validate_report(
        self,
        *,
        execution_id: UUID,
        report: ResearchReportSchema,
        sources_by_id: dict[UUID, Any],
        evidence_by_id: dict[UUID, EvidenceRecordSchema],
        claims_by_id: dict[UUID, ResearchClaimSchema],
        accepted_claim_evidence_pairs: set[tuple[UUID, UUID]],
    ) -> CitationValidationSummary:
        """Strictly validate every finding, section, and reference in a synthesized report."""
        results: list[CitationValidationItem] = []

        # 1. Validate References
        for ref in report.references:
            key = f"ref:{ref.ref_number}:{ref.source_id}"
            src = sources_by_id.get(ref.source_id)
            if src is None:
                results.append(
                    CitationValidationItem(
                        citation_key=key,
                        target_type="REPORT_REFERENCE",
                        claimed_source_id=ref.source_id,
                        claimed_url=ref.url,
                        status=CitationValidationStatus.INVALID_SOURCE,
                        valid=False,
                        message=f"Reference source '{ref.source_id}' does not exist in persisted sources.",
                    )
                )
                continue
            if src.execution_id != execution_id:
                results.append(
                    CitationValidationItem(
                        citation_key=key,
                        target_type="REPORT_REFERENCE",
                        claimed_source_id=ref.source_id,
                        claimed_url=ref.url,
                        status=CitationValidationStatus.CROSS_EXECUTION_REFERENCE,
                        valid=False,
                        message=f"Reference source '{ref.source_id}' belongs to a different execution.",
                    )
                )
                continue
            if ref.canonical_url != src.canonical_url or ref.url != src.url:
                results.append(
                    CitationValidationItem(
                        citation_key=key,
                        target_type="REPORT_REFERENCE",
                        claimed_source_id=ref.source_id,
                        claimed_url=ref.url,
                        status=CitationValidationStatus.INVALID_SOURCE,
                        valid=False,
                        message="Reference URL does not match persisted ResearchSource canonical URL.",
                    )
                )
                continue

            bad_ev = [
                eid
                for eid in ref.evidence_ids
                if eid not in evidence_by_id
                or evidence_by_id[eid].execution_id != execution_id
                or evidence_by_id[eid].source_id != ref.source_id
                or evidence_by_id[eid].verification_status != EvidenceVerificationStatus.VERIFIED
            ]
            if bad_ev:
                results.append(
                    CitationValidationItem(
                        citation_key=key,
                        target_type="REPORT_REFERENCE",
                        claimed_source_id=ref.source_id,
                        claimed_evidence_id=bad_ev[0],
                        claimed_url=ref.url,
                        status=CitationValidationStatus.INVALID_EVIDENCE,
                        valid=False,
                        message=f"Reference cites unverified/mismatched evidence '{bad_ev[0]}'.",
                    )
                )
                continue

            results.append(
                CitationValidationItem(
                    citation_key=key,
                    target_type="REPORT_REFERENCE",
                    claimed_source_id=ref.source_id,
                    claimed_url=ref.url,
                    status=CitationValidationStatus.VALID,
                    valid=True,
                    message="Reference source and linked evidence verified.",
                )
            )

        # 2. Validate Findings
        for finding in report.key_findings:
            self._validate_block_citations(
                key_prefix=f"finding:{finding.finding_id}",
                target_type="REPORT_FINDING",
                execution_id=execution_id,
                claim_ids=finding.claim_ids,
                evidence_ids=finding.evidence_ids,
                source_ids=finding.citation_source_ids,
                support_status=finding.support_status,
                allow_empty_evidence=(
                    report.status == ReportStatus.INSUFFICIENT_EVIDENCE
                    or finding.support_status
                    in {ClaimSupportStatus.UNSUPPORTED, ClaimSupportStatus.INSUFFICIENT_EVIDENCE}
                ),
                sources_by_id=sources_by_id,
                evidence_by_id=evidence_by_id,
                claims_by_id=claims_by_id,
                accepted_pairs=accepted_claim_evidence_pairs,
                results=results,
            )

        # 3. Validate Detailed Analysis Sections
        for section in report.detailed_analysis:
            self._validate_block_citations(
                key_prefix=f"section:{section.section_id}",
                target_type="REPORT_SECTION",
                execution_id=execution_id,
                claim_ids=section.claim_ids,
                evidence_ids=section.evidence_ids,
                source_ids=section.citation_source_ids,
                support_status=None,
                allow_empty_evidence=(
                    section.is_interpretation
                    or report.status == ReportStatus.INSUFFICIENT_EVIDENCE
                ),
                sources_by_id=sources_by_id,
                evidence_by_id=evidence_by_id,
                claims_by_id=claims_by_id,
                accepted_pairs=accepted_claim_evidence_pairs,
                results=results,
            )

        return self._summarize(results)

    def _validate_block_citations(
        self,
        *,
        key_prefix: str,
        target_type: str,
        execution_id: UUID,
        claim_ids: list[UUID],
        evidence_ids: list[UUID],
        source_ids: list[UUID],
        support_status: ClaimSupportStatus | None,
        allow_empty_evidence: bool,
        sources_by_id: dict[UUID, Any],
        evidence_by_id: dict[UUID, EvidenceRecordSchema],
        claims_by_id: dict[UUID, ResearchClaimSchema],
        accepted_pairs: set[tuple[UUID, UUID]],
        results: list[CitationValidationItem],
    ) -> None:
        if not evidence_ids and not allow_empty_evidence:
            results.append(
                CitationValidationItem(
                    citation_key=f"{key_prefix}:missing_evidence",
                    target_type=target_type,  # type: ignore[arg-type]
                    status=CitationValidationStatus.UNSUPPORTED_CLAIM,
                    valid=False,
                    message=f"{key_prefix} states factual claims without supporting evidence citations.",
                )
            )
            return

        valid_claims_here: list[UUID] = []
        for cid in claim_ids:
            claim_obj = claims_by_id.get(cid)
            if claim_obj is None:
                results.append(
                    CitationValidationItem(
                        citation_key=f"{key_prefix}:claim:{cid}",
                        target_type=target_type,  # type: ignore[arg-type]
                        claimed_claim_id=cid,
                        status=CitationValidationStatus.INVALID_EVIDENCE,
                        valid=False,
                        message=f"Cited claim '{cid}' does not exist.",
                    )
                )
                continue
            if claim_obj.execution_id != execution_id:
                results.append(
                    CitationValidationItem(
                        citation_key=f"{key_prefix}:claim:{cid}",
                        target_type=target_type,  # type: ignore[arg-type]
                        claimed_claim_id=cid,
                        status=CitationValidationStatus.CROSS_EXECUTION_REFERENCE,
                        valid=False,
                        message=f"Cited claim '{cid}' crosses execution boundaries.",
                    )
                )
                continue
            if (
                support_status in {ClaimSupportStatus.SUPPORTED, ClaimSupportStatus.PARTIALLY_SUPPORTED}
                and claim_obj.support_status
                in {ClaimSupportStatus.UNSUPPORTED, ClaimSupportStatus.INSUFFICIENT_EVIDENCE}
            ):
                results.append(
                    CitationValidationItem(
                        citation_key=f"{key_prefix}:claim:{cid}",
                        target_type=target_type,  # type: ignore[arg-type]
                        claimed_claim_id=cid,
                        status=CitationValidationStatus.UNSUPPORTED_CLAIM,
                        valid=False,
                        message=f"Finding presents unsupported claim '{cid}' as supported.",
                    )
                )
                continue
            valid_claims_here.append(cid)

        derived_sources: set[UUID] = set()
        for eid in evidence_ids:
            ev = evidence_by_id.get(eid)
            c_key = f"{key_prefix}:ev:{eid}"
            if ev is None:
                results.append(
                    CitationValidationItem(
                        citation_key=c_key,
                        target_type=target_type,  # type: ignore[arg-type]
                        claimed_evidence_id=eid,
                        status=CitationValidationStatus.INVALID_EVIDENCE,
                        valid=False,
                        message=f"Report cites unknown evidence ID '{eid}'.",
                    )
                )
                continue
            if ev.execution_id != execution_id:
                results.append(
                    CitationValidationItem(
                        citation_key=c_key,
                        target_type=target_type,  # type: ignore[arg-type]
                        claimed_evidence_id=eid,
                        claimed_source_id=ev.source_id,
                        status=CitationValidationStatus.CROSS_EXECUTION_REFERENCE,
                        valid=False,
                        message=f"Report cites cross-execution evidence '{eid}'.",
                    )
                )
                continue
            src = sources_by_id.get(ev.source_id)
            if src is None or src.execution_id != execution_id:
                results.append(
                    CitationValidationItem(
                        citation_key=c_key,
                        target_type=target_type,  # type: ignore[arg-type]
                        claimed_evidence_id=eid,
                        claimed_source_id=ev.source_id,
                        status=CitationValidationStatus.INVALID_SOURCE,
                        valid=False,
                        message=f"Evidence '{eid}' source '{ev.source_id}' is missing or invalid.",
                    )
                )
                continue
            if ev.verification_status != EvidenceVerificationStatus.VERIFIED:
                results.append(
                    CitationValidationItem(
                        citation_key=c_key,
                        target_type=target_type,  # type: ignore[arg-type]
                        claimed_evidence_id=eid,
                        claimed_source_id=ev.source_id,
                        status=CitationValidationStatus.QUOTE_MISMATCH,
                        valid=False,
                        message=f"Evidence '{eid}' is unverified ({ev.verification_status.value}).",
                    )
                )
                continue

            if valid_claims_here and not any(
                (cid, eid) in accepted_pairs for cid in valid_claims_here
            ):
                results.append(
                    CitationValidationItem(
                        citation_key=c_key,
                        target_type=target_type,  # type: ignore[arg-type]
                        claimed_evidence_id=eid,
                        claimed_source_id=ev.source_id,
                        claimed_claim_id=valid_claims_here[0],
                        status=CitationValidationStatus.UNSUPPORTED_CLAIM,
                        valid=False,
                        message=f"Evidence '{eid}' is not mapped to any cited claim via an accepted ClaimEvidence link.",
                    )
                )
                continue

            derived_sources.add(ev.source_id)
            results.append(
                CitationValidationItem(
                    citation_key=c_key,
                    target_type=target_type,  # type: ignore[arg-type]
                    claimed_evidence_id=eid,
                    claimed_source_id=ev.source_id,
                    status=CitationValidationStatus.VALID,
                    valid=True,
                    message="Verified evidence citation.",
                )
            )

        for sid in source_ids:
            if sid not in sources_by_id:
                results.append(
                    CitationValidationItem(
                        citation_key=f"{key_prefix}:src:{sid}",
                        target_type=target_type,  # type: ignore[arg-type]
                        claimed_source_id=sid,
                        status=CitationValidationStatus.INVALID_SOURCE,
                        valid=False,
                        message=f"Cited source '{sid}' does not exist.",
                    )
                )
            elif evidence_ids and sid not in derived_sources:
                results.append(
                    CitationValidationItem(
                        citation_key=f"{key_prefix}:src:{sid}",
                        target_type=target_type,  # type: ignore[arg-type]
                        claimed_source_id=sid,
                        status=CitationValidationStatus.INVALID_SOURCE,
                        valid=False,
                        message=f"Source '{sid}' is not backed by cited evidence IDs.",
                    )
                )

    @staticmethod
    def _summarize(results: list[CitationValidationItem]) -> CitationValidationSummary:
        valid_count = sum(1 for item in results if item.valid)
        invalid_count = len(results) - valid_count
        return CitationValidationSummary(
            total_checked=len(results),
            valid_count=valid_count,
            invalid_count=invalid_count,
            results=results,
            all_valid=(invalid_count == 0),
        )
