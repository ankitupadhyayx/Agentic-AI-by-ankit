"""Strongly typed Pydantic v2 schemas for Phase 5 evidence, claims, conflicts, and reports."""

from datetime import datetime, timezone
from enum import Enum
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field


class EvidenceType(str, Enum):
    DIRECT_QUOTE = "DIRECT_QUOTE"
    STATISTICAL = "STATISTICAL"
    TECHNICAL_FACT = "TECHNICAL_FACT"
    METHODOLOGY = "METHODOLOGY"
    DATE_EVENT = "DATE_EVENT"
    OPINION_ATTRIBUTED = "OPINION_ATTRIBUTED"


class EvidenceVerificationStatus(str, Enum):
    VERIFIED = "VERIFIED"
    UNVERIFIED = "UNVERIFIED"
    QUOTE_MISMATCH = "QUOTE_MISMATCH"
    SOURCE_UNAVAILABLE = "SOURCE_UNAVAILABLE"


class ClaimCategory(str, Enum):
    FACTUAL = "FACTUAL"
    COMPARATIVE = "COMPARATIVE"
    QUANTITATIVE = "QUANTITATIVE"
    TEMPORAL = "TEMPORAL"
    CAUSAL = "CAUSAL"
    METHODOLOGICAL = "METHODOLOGICAL"


class ClaimImportance(str, Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class ClaimSupportStatus(str, Enum):
    SUPPORTED = "SUPPORTED"
    PARTIALLY_SUPPORTED = "PARTIALLY_SUPPORTED"
    CONTRADICTED = "CONTRADICTED"
    UNSUPPORTED = "UNSUPPORTED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


class ClaimRelationStance(str, Enum):
    SUPPORTS = "SUPPORTS"
    PARTIALLY_SUPPORTS = "PARTIALLY_SUPPORTS"
    CONTRADICTS = "CONTRADICTS"
    NEUTRAL_CONTEXT = "NEUTRAL_CONTEXT"


class ConflictCategory(str, Enum):
    DIRECT_CONTRADICTION = "DIRECT_CONTRADICTION"
    NUMERICAL_DISAGREEMENT = "NUMERICAL_DISAGREEMENT"
    DATE_DISAGREEMENT = "DATE_DISAGREEMENT"
    DEFINITIONAL_DIFFERENCE = "DEFINITIONAL_DIFFERENCE"
    METHODOLOGICAL_DIFFERENCE = "METHODOLOGICAL_DIFFERENCE"
    CONTEXTUAL_DIFFERENCE = "CONTEXTUAL_DIFFERENCE"
    UNRESOLVED_DISAGREEMENT = "UNRESOLVED_DISAGREEMENT"


class ConflictSeverity(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class ConflictResolutionStatus(str, Enum):
    UNRESOLVED = "UNRESOLVED"
    CONTEXTUALLY_EXPLAINED = "CONTEXTUALLY_EXPLAINED"
    POTENTIAL_CONFLICT = "POTENTIAL_CONFLICT"


class CitationValidationStatus(str, Enum):
    VALID = "VALID"
    INVALID_SOURCE = "INVALID_SOURCE"
    INVALID_EVIDENCE = "INVALID_EVIDENCE"
    QUOTE_MISMATCH = "QUOTE_MISMATCH"
    UNSUPPORTED_CLAIM = "UNSUPPORTED_CLAIM"
    CROSS_EXECUTION_REFERENCE = "CROSS_EXECUTION_REFERENCE"
    INSUFFICIENT_METADATA = "INSUFFICIENT_METADATA"


class ReportStatus(str, Enum):
    COMPLETED = "COMPLETED"
    COMPLETED_WITH_LIMITATIONS = "COMPLETED_WITH_LIMITATIONS"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    VALIDATION_FAILED = "VALIDATION_FAILED"


class EvidenceRecordSchema(BaseModel):
    """Normalized, verified evidence passage anchored to a real ResearchSource."""

    model_config = ConfigDict(extra="forbid")

    evidence_id: UUID = Field(default_factory=uuid4)
    execution_id: UUID
    source_id: UUID
    source_url: str
    canonical_url: str
    source_title: str
    domain: str
    supporting_text: str = Field(..., min_length=1)
    exact_quote: str = Field(..., min_length=1)
    quote_hash: str
    char_start: int | None = Field(default=None, ge=0)
    char_end: int | None = Field(default=None, ge=0)
    section_hint: str | None = None
    claim_ids: list[UUID] = Field(default_factory=list)
    evidence_type: EvidenceType = EvidenceType.TECHNICAL_FACT
    relevance_score: float = Field(default=0.0, ge=0.0, le=1.0)
    quality_score: float = Field(default=0.0, ge=0.0, le=1.0)
    published_at: datetime | None = None
    retrieved_at: datetime
    extracted_at: datetime | None = None
    verification_status: EvidenceVerificationStatus = EvidenceVerificationStatus.VERIFIED
    limitations: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class EvidenceCollectionSummary(BaseModel):
    """Output returned by EvidenceCollector."""

    evidence_items: list[EvidenceRecordSchema] = Field(default_factory=list)
    duplicates_removed: int = Field(default=0, ge=0)
    rejected_quotes: int = Field(default=0, ge=0)
    collection_limitations: list[str] = Field(default_factory=list)
    duration_ms: float = Field(default=0.0, ge=0.0)


class ClaimEvidenceLinkSchema(BaseModel):
    """Typed link associating a ResearchClaim with a validated Evidence passage."""

    model_config = ConfigDict(extra="forbid")

    link_id: UUID = Field(default_factory=uuid4)
    execution_id: UUID
    claim_id: UUID
    evidence_id: UUID
    source_id: UUID
    stance: ClaimRelationStance
    relevance_score: float = Field(ge=0.0, le=1.0)
    rationale_summary: str = Field(..., max_length=500)


class ResearchClaimSchema(BaseModel):
    """Structured claim extracted from research context with deterministic support assessment."""

    model_config = ConfigDict(extra="forbid")

    claim_id: UUID = Field(default_factory=uuid4)
    execution_id: UUID
    claim_text: str = Field(..., min_length=5, max_length=1000)
    claim_category: ClaimCategory = ClaimCategory.FACTUAL
    importance: ClaimImportance = ClaimImportance.MEDIUM
    evidence_ids: list[UUID] = Field(default_factory=list)
    support_status: ClaimSupportStatus = ClaimSupportStatus.UNSUPPORTED
    confidence_score: float = Field(default=0.0, ge=0.0, le=1.0)
    confidence_label: Literal["HIGH", "MEDIUM", "LOW", "INSUFFICIENT"] = "INSUFFICIENT"
    conflict_status: Literal["NONE", "CONFLICTING", "POTENTIAL_CONFLICT"] = "NONE"
    limitations: str | None = None


class ResearchConflictSchema(BaseModel):
    """Detected contradiction or contextual disagreement preserved across sources."""

    model_config = ConfigDict(extra="forbid")

    conflict_id: UUID = Field(default_factory=uuid4)
    execution_id: UUID
    claim_ids: list[UUID] = Field(default_factory=list)
    side_a_evidence_ids: list[UUID] = Field(default_factory=list)
    side_b_evidence_ids: list[UUID] = Field(default_factory=list)
    conflict_category: ConflictCategory
    description: str = Field(..., min_length=5, max_length=1000)
    severity: ConflictSeverity = ConflictSeverity.MEDIUM
    resolution_status: ConflictResolutionStatus = ConflictResolutionStatus.UNRESOLVED
    resolution_notes: str | None = Field(default=None, max_length=1000)


class CitationValidationItem(BaseModel):
    """Individual citation integrity verification record."""

    model_config = ConfigDict(extra="forbid")

    citation_key: str
    target_type: Literal["EVIDENCE_PASSAGE", "CLAIM_LINK", "REPORT_FINDING", "REPORT_SECTION", "REPORT_REFERENCE"]
    claimed_source_id: UUID | None = None
    claimed_evidence_id: UUID | None = None
    claimed_claim_id: UUID | None = None
    claimed_url: str | None = None
    quoted_text: str | None = None
    status: CitationValidationStatus
    valid: bool
    message: str


class CitationValidationSummary(BaseModel):
    """Aggregated deterministic citation integrity validation result."""

    total_checked: int = Field(default=0, ge=0)
    valid_count: int = Field(default=0, ge=0)
    invalid_count: int = Field(default=0, ge=0)
    results: list[CitationValidationItem] = Field(default_factory=list)
    all_valid: bool = True


class EvidenceQualitySignal(BaseModel):
    """Explainable strength breakdown for an individual evidence passage."""

    evidence_id: UUID
    source_id: UUID
    domain: str
    quality_score: float = Field(ge=0.0, le=1.0)
    freshness_component: float = Field(ge=0.0, le=1.0)
    directness_component: float = Field(ge=0.0, le=1.0)
    source_trust_component: float = Field(ge=0.0, le=1.0)
    corroboration_domains: int = Field(ge=0)


class CoverageMetricsSummary(BaseModel):
    """Quantitative coverage and validation summary (distinct from subjective truth)."""

    total_sources: int = Field(default=0, ge=0)
    extracted_sources: int = Field(default=0, ge=0)
    failed_extraction_sources: int = Field(default=0, ge=0)
    total_evidence_passages: int = Field(default=0, ge=0)
    verified_evidence_passages: int = Field(default=0, ge=0)
    duplicate_evidence_removed: int = Field(default=0, ge=0)
    total_claims: int = Field(default=0, ge=0)
    supported_claims: int = Field(default=0, ge=0)
    partially_supported_claims: int = Field(default=0, ge=0)
    unsupported_claims: int = Field(default=0, ge=0)
    contradicted_claims: int = Field(default=0, ge=0)
    insufficient_evidence_claims: int = Field(default=0, ge=0)
    valid_citations: int = Field(default=0, ge=0)
    invalid_citations: int = Field(default=0, ge=0)
    potential_conflicts: int = Field(default=0, ge=0)
    unresolved_conflicts: int = Field(default=0, ge=0)
    evidence_coverage_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    average_evidence_quality: float = Field(default=0.0, ge=0.0, le=1.0)


class ReportFinding(BaseModel):
    """Single key research finding strictly linked to claims, evidence, and sources."""

    model_config = ConfigDict(extra="forbid")

    finding_id: str
    statement: str = Field(..., min_length=5, max_length=1500)
    claim_ids: list[UUID] = Field(default_factory=list)
    evidence_ids: list[UUID] = Field(default_factory=list)
    citation_source_ids: list[UUID] = Field(default_factory=list)
    support_status: ClaimSupportStatus
    confidence_label: Literal["HIGH", "MEDIUM", "LOW", "INSUFFICIENT"]


class ReportAnalysisSection(BaseModel):
    """Thematic detailed analysis section separating sourced facts from interpretation."""

    model_config = ConfigDict(extra="forbid")

    section_id: str
    heading: str = Field(..., min_length=2, max_length=200)
    content: str = Field(..., min_length=10, max_length=4000)
    claim_ids: list[UUID] = Field(default_factory=list)
    evidence_ids: list[UUID] = Field(default_factory=list)
    citation_source_ids: list[UUID] = Field(default_factory=list)
    is_interpretation: bool = False


class ReportComparisonTable(BaseModel):
    """Optional structured comparison table rendered cleanly in JSON and Markdown."""

    model_config = ConfigDict(extra="forbid")

    caption: str
    columns: list[str] = Field(default_factory=list, max_length=8)
    rows: list[list[str]] = Field(default_factory=list, max_length=20)
    evidence_ids: list[UUID] = Field(default_factory=list)


class ReportConflictEntry(BaseModel):
    """Conflict summary presented explicitly in the final report."""

    model_config = ConfigDict(extra="forbid")

    conflict_id: UUID
    summary: str
    conflict_category: ConflictCategory
    severity: ConflictSeverity
    resolution_status: ConflictResolutionStatus
    side_a_evidence_ids: list[UUID] = Field(default_factory=list)
    side_b_evidence_ids: list[UUID] = Field(default_factory=list)
    context_notes: str | None = None


class ReportReference(BaseModel):
    """Verified reference anchored strictly to a persisted ResearchSourceRecord."""

    model_config = ConfigDict(extra="forbid")

    ref_number: int = Field(..., ge=1)
    source_id: UUID
    title: str
    url: str
    canonical_url: str
    domain: str
    published_at: datetime | None = None
    retrieved_at: datetime
    evidence_ids: list[UUID] = Field(default_factory=list)


class ResearchReportSchema(BaseModel):
    """Complete professional structured research report."""

    model_config = ConfigDict(extra="forbid")

    report_id: UUID = Field(default_factory=uuid4)
    execution_id: UUID
    research_goal: str
    title: str
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    status: ReportStatus
    provider: str
    model: str | None = None
    validation_passed: bool = True
    validation_errors: list[str] = Field(default_factory=list)
    repair_attempts: int = Field(default=0, ge=0)
    executive_summary: str
    research_objectives: list[str] = Field(default_factory=list)
    research_methodology: str
    key_findings: list[ReportFinding] = Field(default_factory=list)
    detailed_analysis: list[ReportAnalysisSection] = Field(default_factory=list)
    comparison_table: ReportComparisonTable | None = None
    conflicting_information: list[ReportConflictEntry] = Field(default_factory=list)
    evidence_limitations: list[str] = Field(default_factory=list)
    conclusion: str
    further_research_suggestions: list[str] = Field(default_factory=list)
    references: list[ReportReference] = Field(default_factory=list)
    quality_summary: CoverageMetricsSummary
    markdown_content: str = ""


# ---------------------------------------------------------------------------
# Strict Gemini Structured Output Payloads (no dicts/unbounded unions!)
# ---------------------------------------------------------------------------


class LLMEvidenceSelectionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    segment_id: str = Field(..., min_length=1, max_length=32)
    evidence_type: EvidenceType
    exact_quote: str = Field(..., min_length=10, max_length=1200)
    relevance_score: float = Field(ge=0.0, le=1.0)


class LLMEvidenceSelectionPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    selected_passages: list[LLMEvidenceSelectionItem] = Field(default_factory=list, max_length=40)


class LLMClaimEvidenceRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_ref: str = Field(..., min_length=1, max_length=64)
    stance: ClaimRelationStance
    relevance_score: float = Field(ge=0.0, le=1.0)
    rationale_summary: str = Field(..., min_length=3, max_length=400)


class LLMExtractedClaimItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim_text: str = Field(..., min_length=5, max_length=800)
    claim_category: ClaimCategory
    importance: ClaimImportance
    evidence_links: list[LLMClaimEvidenceRef] = Field(default_factory=list, max_length=12)
    limitations: str | None = Field(default=None, max_length=400)


class LLMClaimExtractionPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claims: list[LLMExtractedClaimItem] = Field(default_factory=list, max_length=25)


class LLMConflictItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim_refs: list[str] = Field(default_factory=list, max_length=6)
    side_a_evidence_refs: list[str] = Field(..., min_length=1, max_length=6)
    side_b_evidence_refs: list[str] = Field(..., min_length=1, max_length=6)
    conflict_category: ConflictCategory
    description: str = Field(..., min_length=10, max_length=800)
    severity: ConflictSeverity
    resolution_status: ConflictResolutionStatus
    resolution_notes: str | None = Field(default=None, max_length=600)


class LLMConflictAnalysisPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conflicts: list[LLMConflictItem] = Field(default_factory=list, max_length=15)


class LLMReportFindingItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    statement: str = Field(..., min_length=5, max_length=1200)
    claim_refs: list[str] = Field(default_factory=list, max_length=8)
    evidence_refs: list[str] = Field(default_factory=list, max_length=10)
    support_status: ClaimSupportStatus


class LLMReportSectionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    heading: str = Field(..., min_length=2, max_length=160)
    content: str = Field(..., min_length=15, max_length=3500)
    claim_refs: list[str] = Field(default_factory=list, max_length=10)
    evidence_refs: list[str] = Field(default_factory=list, max_length=12)
    is_interpretation: bool = False


class LLMReportComparisonTable(BaseModel):
    model_config = ConfigDict(extra="forbid")

    caption: str = Field(..., min_length=3, max_length=200)
    columns: list[str] = Field(..., min_length=2, max_length=6)
    rows: list[list[str]] = Field(..., min_length=1, max_length=15)
    evidence_refs: list[str] = Field(default_factory=list, max_length=12)


class LLMReportSynthesisPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(..., min_length=5, max_length=250)
    executive_summary: str = Field(..., min_length=20, max_length=3000)
    research_objectives: list[str] = Field(..., min_length=1, max_length=8)
    research_methodology: str = Field(..., min_length=15, max_length=2000)
    key_findings: list[LLMReportFindingItem] = Field(default_factory=list, max_length=15)
    detailed_analysis: list[LLMReportSectionItem] = Field(..., min_length=1, max_length=10)
    comparison_table: LLMReportComparisonTable | None = None
    evidence_limitations: list[str] = Field(default_factory=list, max_length=15)
    conclusion: str = Field(..., min_length=20, max_length=2500)
    further_research_suggestions: list[str] = Field(default_factory=list, max_length=8)
