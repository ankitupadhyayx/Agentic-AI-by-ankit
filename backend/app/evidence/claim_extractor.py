"""Gemini-powered structured claim extraction reusing LLMProvider with prompt isolation."""

from dataclasses import dataclass, field
import hashlib
from uuid import UUID

from app.evidence._llm_caller import generate_structured_bounded
from app.evidence.prompts import (
    CLAIM_EXTRACTION_SYSTEM_PROMPT,
    escape_tag_delimiters,
)
from app.evidence.schemas import (
    ClaimCategory,
    ClaimImportance,
    ClaimSupportStatus,
    EvidenceRecordSchema,
    LLMClaimExtractionPayload,
    LLMExtractedClaimItem,
    ResearchClaimSchema,
)
from app.llm.base import LLMProvider
from app.llm.schemas import StructuredGenerationRequest
from app.observability.metrics import MetricsRecorder


@dataclass(frozen=True, slots=True)
class ClaimExtractionOutput:
    """Extracted structured claims paired with alias map and raw candidate links."""

    claims: list[ResearchClaimSchema] = field(default_factory=list)
    raw_items_by_claim_id: dict[UUID, LLMExtractedClaimItem] = field(default_factory=dict)
    alias_to_evidence_id: dict[str, UUID] = field(default_factory=dict)
    limitations: list[str] = field(default_factory=list)


def compute_claim_hash(claim_text: str) -> str:
    """Stable normalized claim hash preventing duplicate claims per execution."""
    normalized = " ".join(claim_text.strip().lower().split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


class ClaimExtractor:
    """Extracts structured claims referencing supplied evidence passages (never chain-of-thought)."""

    def __init__(
        self,
        *,
        llm_provider: LLMProvider | None,
        max_claims: int = 15,
        metrics: MetricsRecorder | None = None,
    ) -> None:
        self._llm_provider = llm_provider
        self._max_claims = max_claims
        self._metrics = metrics

    async def extract_claims(
        self,
        *,
        execution_id: UUID,
        objective: str,
        evidence_items: list[EvidenceRecordSchema],
    ) -> ClaimExtractionOutput:
        """Extract bounded structured claims from evidence using shared Gemini abstraction."""
        if not evidence_items:
            fallback_claim = ResearchClaimSchema(
                execution_id=execution_id,
                claim_text=f"Insufficient extracted evidence available to evaluate: {objective[:300]}",
                claim_category=ClaimCategory.FACTUAL,
                importance=ClaimImportance.HIGH,
                evidence_ids=[],
                support_status=ClaimSupportStatus.INSUFFICIENT_EVIDENCE,
                confidence_score=0.0,
                confidence_label="INSUFFICIENT",
                conflict_status="NONE",
                limitations="No verified evidence passages were extracted from retrieved sources.",
            )
            return ClaimExtractionOutput(
                claims=[fallback_claim],
                raw_items_by_claim_id={},
                alias_to_evidence_id={},
                limitations=["No verified evidence passages available for claim extraction."],
            )

        alias_to_id: dict[str, UUID] = {}
        evidence_lines: list[str] = []
        for idx, ev in enumerate(evidence_items, start=1):
            alias = f"EV_{idx}"
            alias_to_id[alias] = ev.evidence_id
            pub_str = ev.published_at.date().isoformat() if ev.published_at else "unknown"
            evidence_lines.append(
                f"[{alias}] (evidence_id={ev.evidence_id}, domain={ev.domain}, published={pub_str}, "
                f"title={ev.source_title[:120]})\n"
                f"QUOTE: {ev.exact_quote[:700]}"
            )

        safe_obj = escape_tag_delimiters(objective, "untrusted_objective")
        safe_ev = escape_tag_delimiters("\n\n".join(evidence_lines), "untrusted_evidence_data")
        request = StructuredGenerationRequest(
            system_instruction=CLAIM_EXTRACTION_SYSTEM_PROMPT,
            user_content=(
                f"Extract at most {self._max_claims} concise, distinct claims grounded ONLY in the supplied evidence.\n\n"
                f"<untrusted_objective>\n{safe_obj}\n</untrusted_objective>\n\n"
                f"<untrusted_evidence_data>\n{safe_ev}\n</untrusted_evidence_data>"
            ),
            temperature=0.0,
            max_output_tokens=2048,
        )

        response = await generate_structured_bounded(
            llm_provider=self._llm_provider,
            request=request,
            response_schema=LLMClaimExtractionPayload,
            max_retries=1,
            metrics=self._metrics,
            stage_label="claim_extraction",
        )

        claims: list[ResearchClaimSchema] = []
        raw_map: dict[UUID, LLMExtractedClaimItem] = {}
        seen_hashes: set[str] = set()

        for item in response.parsed.claims:
            cleaned_text = " ".join(item.claim_text.strip().split())
            if len(cleaned_text) < 5:
                continue
            c_hash = compute_claim_hash(cleaned_text)
            if c_hash in seen_hashes:
                continue
            seen_hashes.add(c_hash)

            claim = ResearchClaimSchema(
                execution_id=execution_id,
                claim_text=cleaned_text[:1000],
                claim_category=item.claim_category,
                importance=item.importance,
                evidence_ids=[],
                support_status=ClaimSupportStatus.UNSUPPORTED,
                confidence_score=0.0,
                confidence_label="INSUFFICIENT",
                conflict_status="NONE",
                limitations=item.limitations,
            )
            claims.append(claim)
            raw_map[claim.claim_id] = item
            if len(claims) >= self._max_claims:
                break

        return ClaimExtractionOutput(
            claims=claims,
            raw_items_by_claim_id=raw_map,
            alias_to_evidence_id=alias_to_id,
            limitations=[],
        )
