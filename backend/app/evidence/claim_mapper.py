"""Deterministic ClaimEvidenceMapper enforcing evidence ID allowlisting and support scoring."""

from dataclasses import dataclass, field
import re
from uuid import UUID

from app.evidence.claim_extractor import ClaimExtractionOutput
from app.evidence.schemas import (
    CitationValidationItem,
    CitationValidationStatus,
    ClaimEvidenceLinkSchema,
    ClaimRelationStance,
    ClaimSupportStatus,
    EvidenceRecordSchema,
    EvidenceVerificationStatus,
    ResearchClaimSchema,
)

_TOKEN_RE = re.compile(r"[A-Za-z0-9]{2,}")
_STOPWORDS = frozenset(
    {
        "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
        "have", "has", "will", "into", "over", "than", "their", "they", "which",
    }
)


@dataclass(slots=True)
class ClaimMappingResult:
    """Validated claims, ClaimEvidence links, and rejected invalid link citations."""

    claims: list[ResearchClaimSchema] = field(default_factory=list)
    links: list[ClaimEvidenceLinkSchema] = field(default_factory=list)
    rejected_link_checks: list[CitationValidationItem] = field(default_factory=list)
    mapped_claim_count: int = 0
    unsupported_claim_count: int = 0


def _meaningful_tokens(text: str) -> set[str]:
    return {
        tok.lower()
        for tok in _TOKEN_RE.findall(text)
        if tok.lower() not in _STOPWORDS
    }


def _lexical_overlap(claim_text: str, evidence_text: str) -> float:
    c_tokens = _meaningful_tokens(claim_text)
    if not c_tokens:
        return 0.0
    e_tokens = _meaningful_tokens(evidence_text)
    return len(c_tokens & e_tokens) / max(1, min(len(c_tokens), 10))


class ClaimEvidenceMapper:
    """Maps extracted claims cleanly onto verified Evidence records for one execution."""

    def map_claims(
        self,
        *,
        execution_id: UUID,
        extraction: ClaimExtractionOutput,
        evidence_items: list[EvidenceRecordSchema],
        valid_source_ids: set[UUID],
    ) -> ClaimMappingResult:
        """Validate model-proposed evidence links and evaluate claim support deterministically."""
        ev_by_id: dict[UUID, EvidenceRecordSchema] = {
            ev.evidence_id: ev for ev in evidence_items
        }
        alias_map = extraction.alias_to_evidence_id

        links: list[ClaimEvidenceLinkSchema] = []
        rejected_checks: list[CitationValidationItem] = []

        for claim in extraction.claims:
            raw_item = extraction.raw_items_by_claim_id.get(claim.claim_id)
            candidate_links = raw_item.evidence_links if raw_item is not None else []
            seen_ev_ids: set[UUID] = set()
            claim_links: list[ClaimEvidenceLinkSchema] = []

            for ref in candidate_links:
                resolved_id = self._resolve_evidence_ref(ref.evidence_ref, alias_map, ev_by_id)
                if resolved_id is None:
                    rejected_checks.append(
                        CitationValidationItem(
                            citation_key=f"claim:{claim.claim_id}:ref:{ref.evidence_ref}",
                            target_type="CLAIM_LINK",
                            claimed_claim_id=claim.claim_id,
                            status=CitationValidationStatus.INVALID_EVIDENCE,
                            valid=False,
                            message=(
                                f"Rejected fabricated or unknown evidence reference '{ref.evidence_ref}'."
                            ),
                        )
                    )
                    continue

                ev = ev_by_id.get(resolved_id)
                if ev is None:
                    rejected_checks.append(
                        CitationValidationItem(
                            citation_key=f"claim:{claim.claim_id}:ev:{resolved_id}",
                            target_type="CLAIM_LINK",
                            claimed_claim_id=claim.claim_id,
                            claimed_evidence_id=resolved_id,
                            status=CitationValidationStatus.INVALID_EVIDENCE,
                            valid=False,
                            message=f"Evidence '{resolved_id}' does not exist.",
                        )
                    )
                    continue

                if ev.execution_id != execution_id:
                    rejected_checks.append(
                        CitationValidationItem(
                            citation_key=f"claim:{claim.claim_id}:ev:{resolved_id}",
                            target_type="CLAIM_LINK",
                            claimed_claim_id=claim.claim_id,
                            claimed_evidence_id=resolved_id,
                            claimed_source_id=ev.source_id,
                            status=CitationValidationStatus.CROSS_EXECUTION_REFERENCE,
                            valid=False,
                            message=(
                                f"Evidence '{resolved_id}' belongs to execution '{ev.execution_id}', not '{execution_id}'."
                            ),
                        )
                    )
                    continue

                if ev.source_id not in valid_source_ids:
                    rejected_checks.append(
                        CitationValidationItem(
                            citation_key=f"claim:{claim.claim_id}:ev:{resolved_id}",
                            target_type="CLAIM_LINK",
                            claimed_claim_id=claim.claim_id,
                            claimed_evidence_id=resolved_id,
                            claimed_source_id=ev.source_id,
                            status=CitationValidationStatus.INVALID_SOURCE,
                            valid=False,
                            message=f"Evidence '{resolved_id}' lacks a valid source in this execution.",
                        )
                    )
                    continue

                if ev.verification_status != EvidenceVerificationStatus.VERIFIED:
                    rejected_checks.append(
                        CitationValidationItem(
                            citation_key=f"claim:{claim.claim_id}:ev:{resolved_id}",
                            target_type="CLAIM_LINK",
                            claimed_claim_id=claim.claim_id,
                            claimed_evidence_id=resolved_id,
                            claimed_source_id=ev.source_id,
                            status=CitationValidationStatus.QUOTE_MISMATCH,
                            valid=False,
                            message=f"Evidence '{resolved_id}' is not quote-verified ({ev.verification_status.value}).",
                        )
                    )
                    continue

                if resolved_id in seen_ev_ids:
                    continue
                seen_ev_ids.add(resolved_id)

                overlap = _lexical_overlap(claim.claim_text, ev.exact_quote)
                blended_rel = round(
                    max(0.0, min(1.0, 0.7 * ref.relevance_score + 0.3 * min(1.0, overlap * 1.5))),
                    4,
                )
                stance = ref.stance
                if blended_rel < 0.30 and stance == ClaimRelationStance.SUPPORTS:
                    stance = ClaimRelationStance.PARTIALLY_SUPPORTS

                link = ClaimEvidenceLinkSchema(
                    execution_id=execution_id,
                    claim_id=claim.claim_id,
                    evidence_id=ev.evidence_id,
                    source_id=ev.source_id,
                    stance=stance,
                    relevance_score=blended_rel,
                    rationale_summary=ref.rationale_summary[:500],
                )
                claim_links.append(link)
                links.append(link)
                if claim.claim_id not in ev.claim_ids:
                    ev.claim_ids.append(claim.claim_id)

            # Update claim status and confidence deterministically from verified links.
            self._evaluate_claim_support(
                claim=claim,
                claim_links=claim_links,
                ev_by_id=ev_by_id,
                has_any_evidence=(len(evidence_items) > 0),
            )

        mapped_count = sum(
            1
            for c in extraction.claims
            if c.support_status
            in {
                ClaimSupportStatus.SUPPORTED,
                ClaimSupportStatus.PARTIALLY_SUPPORTED,
                ClaimSupportStatus.CONTRADICTED,
            }
        )
        unsupported_count = sum(
            1
            for c in extraction.claims
            if c.support_status
            in {ClaimSupportStatus.UNSUPPORTED, ClaimSupportStatus.INSUFFICIENT_EVIDENCE}
        )

        return ClaimMappingResult(
            claims=extraction.claims,
            links=links,
            rejected_link_checks=rejected_checks,
            mapped_claim_count=mapped_count,
            unsupported_claim_count=unsupported_count,
        )

    @staticmethod
    def _resolve_evidence_ref(
        raw_ref: str,
        alias_map: dict[str, UUID],
        ev_by_id: dict[UUID, EvidenceRecordSchema],
    ) -> UUID | None:
        cleaned = raw_ref.strip()
        if cleaned in alias_map:
            return alias_map[cleaned]
        try:
            parsed_uuid = UUID(cleaned)
            return parsed_uuid if parsed_uuid in ev_by_id else parsed_uuid
        except ValueError:
            return None

    @staticmethod
    def _evaluate_claim_support(
        *,
        claim: ResearchClaimSchema,
        claim_links: list[ClaimEvidenceLinkSchema],
        ev_by_id: dict[UUID, EvidenceRecordSchema],
        has_any_evidence: bool,
    ) -> None:
        claim.evidence_ids = [link.evidence_id for link in claim_links]

        supports = [l for l in claim_links if l.stance == ClaimRelationStance.SUPPORTS]
        partial = [l for l in claim_links if l.stance == ClaimRelationStance.PARTIALLY_SUPPORTS]
        contradicts = [l for l in claim_links if l.stance == ClaimRelationStance.CONTRADICTS]

        if contradicts and (supports or partial):
            claim.support_status = ClaimSupportStatus.CONTRADICTED
            claim.conflict_status = "CONFLICTING"
        elif contradicts:
            claim.support_status = ClaimSupportStatus.CONTRADICTED
            claim.conflict_status = "CONFLICTING"
        elif supports:
            distinct_domains = {
                ev_by_id[l.evidence_id].domain
                for l in supports
                if l.evidence_id in ev_by_id
            }
            avg_rel = sum(l.relevance_score for l in supports) / len(supports)
            if avg_rel >= 0.50:
                claim.support_status = ClaimSupportStatus.SUPPORTED
            else:
                claim.support_status = ClaimSupportStatus.PARTIALLY_SUPPORTED
            claim.conflict_status = "NONE"
            _ = distinct_domains
        elif partial:
            claim.support_status = ClaimSupportStatus.PARTIALLY_SUPPORTED
            claim.conflict_status = "NONE"
        else:
            claim.support_status = (
                ClaimSupportStatus.UNSUPPORTED
                if has_any_evidence
                else ClaimSupportStatus.INSUFFICIENT_EVIDENCE
            )
            claim.conflict_status = "NONE"
            claim.confidence_score = 0.0
            claim.confidence_label = "INSUFFICIENT"
            if not claim.limitations:
                claim.limitations = (
                    "No valid supporting evidence passages matched this claim."
                )
            return

        # Compute bounded explainable confidence score.
        supporting_set = supports + partial
        if supporting_set:
            distinct_domains = {
                ev_by_id[l.evidence_id].domain
                for l in supporting_set
                if l.evidence_id in ev_by_id
            }
            avg_rel = sum(l.relevance_score for l in supporting_set) / len(supporting_set)
            avg_qual = sum(
                ev_by_id[l.evidence_id].quality_score
                for l in supporting_set
                if l.evidence_id in ev_by_id
            ) / len(supporting_set)
            corroboration_bonus = min(0.25, 0.12 * max(0, len(distinct_domains) - 1))
            conflict_penalty = 0.25 if contradicts else 0.0
            raw_conf = 0.45 * avg_rel + 0.35 * avg_qual + corroboration_bonus - conflict_penalty
            score = round(max(0.05, min(0.95, raw_conf)), 4)
        else:
            score = 0.20

        claim.confidence_score = score
        if claim.support_status == ClaimSupportStatus.CONTRADICTED:
            claim.confidence_label = "LOW"
        elif score >= 0.72 and len(supports) >= 2:
            claim.confidence_label = "HIGH"
        elif score >= 0.45:
            claim.confidence_label = "MEDIUM"
        else:
            claim.confidence_label = "LOW"
