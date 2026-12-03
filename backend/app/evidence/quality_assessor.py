"""Explainable EvidenceQualityAssessor computing trust, freshness, directness, and corroboration."""

from collections import defaultdict
from datetime import datetime, timezone
from uuid import UUID

from app.evidence.schemas import (
    ClaimEvidenceLinkSchema,
    ClaimRelationStance,
    EvidenceQualitySignal,
    EvidenceRecordSchema,
    EvidenceType,
)


class EvidenceQualityAssessor:
    """Evaluates evidence passages using explainable heuristics (never conflating count with truth)."""

    def assess(
        self,
        *,
        evidence_items: list[EvidenceRecordSchema],
        claim_links: list[ClaimEvidenceLinkSchema],
        reference_time: datetime | None = None,
    ) -> list[EvidenceQualitySignal]:
        now = reference_time or datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)

        ev_by_id = {ev.evidence_id: ev for ev in evidence_items}
        domains_by_claim: dict[UUID, set[str]] = defaultdict(set)
        for link in claim_links:
            if link.stance in {ClaimRelationStance.SUPPORTS, ClaimRelationStance.PARTIALLY_SUPPORTS}:
                ev = ev_by_id.get(link.evidence_id)
                if ev is not None:
                    domains_by_claim[link.claim_id].add(ev.domain)

        signals: list[EvidenceQualitySignal] = []
        for ev in evidence_items:
            freshness = self._freshness_component(ev.published_at, now=now)
            directness = self._directness_component(ev)
            trust = max(0.0, min(1.0, ev.quality_score))

            corroboration_domains = max(
                (len(domains_by_claim.get(cid, set())) for cid in ev.claim_ids),
                default=1,
            )
            corroboration_bonus = min(0.15, max(0, corroboration_domains - 1) * 0.075)
            composite = round(
                max(
                    0.0,
                    min(1.0, 0.40 * trust + 0.25 * freshness + 0.25 * directness + corroboration_bonus),
                ),
                4,
            )
            ev.quality_score = composite

            signals.append(
                EvidenceQualitySignal(
                    evidence_id=ev.evidence_id,
                    source_id=ev.source_id,
                    domain=ev.domain,
                    quality_score=composite,
                    freshness_component=freshness,
                    directness_component=directness,
                    source_trust_component=trust,
                    corroboration_domains=corroboration_domains,
                )
            )

        return signals

    @staticmethod
    def _freshness_component(published_at: datetime | None, *, now: datetime) -> float:
        if published_at is None:
            return 0.50
        pub = published_at if published_at.tzinfo else published_at.replace(tzinfo=timezone.utc)
        age_days = max(0.0, (now - pub).total_seconds() / 86400.0)
        if age_days <= 30:
            return 0.95
        if age_days <= 180:
            return 0.80
        if age_days <= 365:
            return 0.65
        if age_days <= 730:
            return 0.45
        return 0.30

    @staticmethod
    def _directness_component(ev: EvidenceRecordSchema) -> float:
        score = 0.45 * ev.relevance_score + 0.35
        if ev.evidence_type in {EvidenceType.STATISTICAL, EvidenceType.DIRECT_QUOTE, EvidenceType.DATE_EVENT}:
            score += 0.15
        if len(ev.exact_quote) >= 80:
            score += 0.05
        return round(max(0.0, min(1.0, score)), 4)
