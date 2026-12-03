"""High-level Phase 5 EvidenceIntelligenceService coordinating collection through report storage."""

import asyncio
from dataclasses import dataclass
import logging
from typing import Any
from uuid import UUID

from app.evidence.citation_validator import CitationValidator
from app.evidence.claim_extractor import ClaimExtractor
from app.evidence.claim_mapper import ClaimEvidenceMapper
from app.evidence.collector import EvidenceCollector
from app.evidence.conflict_detector import ConflictDetector
from app.evidence.coverage_analyzer import CoverageAnalyzer
from app.evidence.exceptions import ReportValidationError
from app.evidence.quality_assessor import EvidenceQualityAssessor
from app.evidence.schemas import (
    CitationValidationSummary,
    ClaimEvidenceLinkSchema,
    CoverageMetricsSummary,
    EvidenceRecordSchema,
    ReportStatus,
    ResearchClaimSchema,
    ResearchConflictSchema,
    ResearchReportSchema,
)
from app.evidence.synthesizer import ReportSynthesisService
from app.orchestration.cancellation import CancellationToken
from app.orchestration.schemas import ExecutionEventType
from app.observability.metrics import MetricsRecorder

_logger = logging.getLogger(__name__)


@dataclass(slots=True)
class Phase5PipelineResult:
    """Complete result bundle produced by Phase 5 execution intelligence."""

    evidence_items: list[EvidenceRecordSchema]
    claims: list[ResearchClaimSchema]
    claim_links: list[ClaimEvidenceLinkSchema]
    conflicts: list[ResearchConflictSchema]
    coverage: CoverageMetricsSummary
    citation_summary: CitationValidationSummary
    report: ResearchReportSchema
    created_new_report: bool = True


class EvidenceIntelligenceService:
    """Orchestrates evidence collection, claims, citation checks, conflicts, coverage, and reporting."""

    def __init__(
        self,
        *,
        repository: Any,
        event_service: Any,
        collector: EvidenceCollector,
        claim_extractor: ClaimExtractor,
        claim_mapper: ClaimEvidenceMapper,
        citation_validator: CitationValidator,
        conflict_detector: ConflictDetector,
        quality_assessor: EvidenceQualityAssessor,
        coverage_analyzer: CoverageAnalyzer,
        synthesizer: ReportSynthesisService,
        metrics: MetricsRecorder | None = None,
    ) -> None:
        self._repository = repository
        self._event_service = event_service
        self._collector = collector
        self._claim_extractor = claim_extractor
        self._claim_mapper = claim_mapper
        self._citation_validator = citation_validator
        self._conflict_detector = conflict_detector
        self._quality_assessor = quality_assessor
        self._coverage_analyzer = coverage_analyzer
        self._synthesizer = synthesizer
        self._metrics = metrics

    async def run_full_pipeline(
        self,
        *,
        execution_id: UUID,
        objective: str,
        plan_summary: str | None = None,
        cancellation_token: CancellationToken | None = None,
        regenerate_report: bool = False,
    ) -> Phase5PipelineResult:
        """Execute stages 3-11 progressively with partial persistence and cancellation guards."""
        self._check_cancelled(cancellation_token)

        if not regenerate_report:
            snapshot = await asyncio.to_thread(
                self._repository.load_existing_phase5_snapshot,
                execution_id,
            )
            if snapshot is not None:
                return Phase5PipelineResult(
                    evidence_items=snapshot["evidence_items"],
                    claims=snapshot["claims"],
                    claim_links=snapshot["claim_links"],
                    conflicts=snapshot["conflicts"],
                    coverage=snapshot["coverage"],
                    citation_summary=snapshot["citation_summary"],
                    report=snapshot["report"],
                    created_new_report=False,
                )

        # Fetch all retrieved ResearchSourceRecords for this execution
        sources = await asyncio.to_thread(
            self._repository.get_execution_sources_raw,
            execution_id,
        )
        sources_by_id = {src.id: src for src in sources if src.execution_id == execution_id}

        # Stage 3: Evidence Collection
        self._check_cancelled(cancellation_token)
        collection = await self._collector.collect(
            execution_id=execution_id,
            objective=objective,
            sources=sources,
        )
        evidence_items = collection.evidence_items
        await asyncio.to_thread(
            self._repository.replace_execution_evidence,
            execution_id,
            evidence_items,
        )
        await asyncio.to_thread(
            self._event_service.record_event,
            execution_id,
            event_type=ExecutionEventType.EVIDENCE_COLLECTED,
            status="SUCCEEDED",
            output_summary=(
                f"Collected {len(evidence_items)} verified evidence passages "
                f"(duplicates_removed={collection.duplicates_removed}, rejected_quotes={collection.rejected_quotes})"
            )[:400],
            duration_ms=collection.duration_ms,
        )

        # Stage 4-5: Claim Extraction & Evidence Mapping
        self._check_cancelled(cancellation_token)
        extraction_out = await self._claim_extractor.extract_claims(
            execution_id=execution_id,
            objective=objective,
            evidence_items=evidence_items,
        )
        mapping = self._claim_mapper.map_claims(
            execution_id=execution_id,
            extraction=extraction_out,
            evidence_items=evidence_items,
            valid_source_ids=set(sources_by_id.keys()),
        )

        # Stage 6: Deterministic Citation Validation on Evidence & Links
        self._check_cancelled(cancellation_token)
        pre_validation = self._citation_validator.validate_evidence_and_claims(
            execution_id=execution_id,
            sources_by_id=sources_by_id,
            evidence_items=evidence_items,
            claims=mapping.claims,
            claim_links=mapping.links,
            pre_rejected_checks=mapping.rejected_link_checks,
        )

        # Stage 7: Conflict Detection (preserving dissent and contextual divergence)
        self._check_cancelled(cancellation_token)
        conflicts = await self._conflict_detector.detect_conflicts(
            execution_id=execution_id,
            claims=mapping.claims,
            claim_links=mapping.links,
            evidence_items=evidence_items,
        )

        # Stage 8: Evidence Quality & Coverage Assessment
        self._quality_assessor.assess(
            evidence_items=evidence_items,
            claim_links=mapping.links,
        )
        coverage = self._coverage_analyzer.analyze(
            sources=sources,
            evidence_items=evidence_items,
            duplicates_removed=collection.duplicates_removed,
            claims=mapping.claims,
            claim_links=mapping.links,
            citation_summary=pre_validation,
            conflicts=conflicts,
        )

        # Persist claims, claim-evidence links, and conflicts before report synthesis
        # so partial intelligence is preserved if synthesis fails or cancels!
        await asyncio.to_thread(
            self._repository.replace_execution_claims_and_conflicts,
            execution_id,
            evidence_items=evidence_items,
            claims=mapping.claims,
            claim_links=mapping.links,
            conflicts=conflicts,
        )

        unresolved_conflicts = sum(
            1 for cf in conflicts if cf.resolution_status.value == "UNRESOLVED"
        )
        if self._metrics is not None:
            self._metrics.record_claims_and_validation(
                claims_extracted=len(mapping.claims),
                claims_mapped=mapping.mapped_claim_count,
                unsupported_claims=mapping.unsupported_claim_count,
                citation_failures=pre_validation.invalid_count,
                conflicts_detected=len(conflicts),
                unresolved_conflicts=unresolved_conflicts,
            )

        await asyncio.to_thread(
            self._event_service.record_event,
            execution_id,
            event_type=ExecutionEventType.CLAIMS_EXTRACTED,
            status="SUCCEEDED",
            output_summary=(
                f"Extracted {len(mapping.claims)} claims "
                f"(mapped={mapping.mapped_claim_count}, unsupported={mapping.unsupported_claim_count})"
            )[:400],
        )
        await asyncio.to_thread(
            self._event_service.record_event,
            execution_id,
            event_type=ExecutionEventType.CITATIONS_VALIDATED,
            status="SUCCEEDED" if pre_validation.all_valid else "WARNING",
            output_summary=(
                f"Pre-report citation checks: {pre_validation.valid_count} valid, "
                f"{pre_validation.invalid_count} invalid"
            )[:400],
        )
        if conflicts:
            await asyncio.to_thread(
                self._event_service.record_event,
                execution_id,
                event_type=ExecutionEventType.CONFLICTS_DETECTED,
                status="SUCCEEDED",
                output_summary=(
                    f"Detected {len(conflicts)} conflict(s) (unresolved={unresolved_conflicts})"
                )[:400],
            )

        # Stage 9-11: Gemini Report Synthesis, Bounded Repair, Final Citation Validation & Persist
        self._check_cancelled(cancellation_token)
        synth_res = await self._synthesizer.synthesize_report(
            execution_id=execution_id,
            objective=objective,
            plan_summary=plan_summary,
            sources_by_id=sources_by_id,
            evidence_items=evidence_items,
            claims=mapping.claims,
            claim_links=mapping.links,
            conflicts=conflicts,
            coverage=coverage,
            collection_limitations=(
                collection.collection_limitations + extraction_out.limitations
            ),
        )

        # Merge pre-validation and final report citation counts onto quality_summary
        final_citation_summary = synth_res.citation_summary
        all_citation_items = list(pre_validation.results) + list(final_citation_summary.results)
        valid_tot = sum(1 for item in all_citation_items if item.valid)
        invalid_tot = len(all_citation_items) - valid_tot
        combined_citation_summary = CitationValidationSummary(
            total_checked=len(all_citation_items),
            valid_count=valid_tot,
            invalid_count=invalid_tot,
            results=all_citation_items,
            all_valid=(invalid_tot == 0),
        )
        synth_res.report.quality_summary.valid_citations = valid_tot
        synth_res.report.quality_summary.invalid_citations = invalid_tot

        persisted_report = await asyncio.to_thread(
            self._repository.save_research_report,
            execution_id=execution_id,
            report=synth_res.report,
            citation_results=final_citation_summary.results,
        )

        if synth_res.report.validation_passed:
            await asyncio.to_thread(
                self._event_service.record_event,
                execution_id,
                event_type=ExecutionEventType.REPORT_GENERATED,
                status="SUCCEEDED",
                output_summary=(
                    f"Persisted report {persisted_report.report_id} ({persisted_report.status.value}, "
                    f"coverage={persisted_report.quality_summary.evidence_coverage_pct:.1f}%)"
                )[:400],
                duration_ms=synth_res.duration_ms,
            )
        else:
            await asyncio.to_thread(
                self._event_service.record_event,
                execution_id,
                event_type=ExecutionEventType.REPORT_VALIDATION_FAILED,
                status="FAILED",
                output_summary=(
                    f"Report {persisted_report.report_id} failed citation integrity validation "
                    f"({final_citation_summary.invalid_count} error(s))"
                )[:400],
                duration_ms=synth_res.duration_ms,
                error_code="REPORT_VALIDATION_FAILED",
            )

        _logger.info(
            "Phase 5 evidence & report pipeline finished",
            extra={
                "execution_id": str(execution_id),
                "evidence_count": len(evidence_items),
                "evidence_duplicates_removed": collection.duplicates_removed,
                "evidence_collection_ms": collection.duration_ms,
                "claim_count": len(mapping.claims),
                "mapped_claim_count": mapping.mapped_claim_count,
                "unsupported_claim_count": mapping.unsupported_claim_count,
                "citation_valid_count": valid_tot,
                "citation_invalid_count": invalid_tot,
                "conflict_count": len(conflicts),
                "unresolved_conflict_count": unresolved_conflicts,
                "report_id": str(persisted_report.report_id),
                "report_status": persisted_report.status.value,
                "report_synthesis_ms": synth_res.duration_ms,
                "repair_attempts": persisted_report.repair_attempts,
            },
        )

        return Phase5PipelineResult(
            evidence_items=evidence_items,
            claims=mapping.claims,
            claim_links=mapping.links,
            conflicts=conflicts,
            coverage=persisted_report.quality_summary,
            citation_summary=combined_citation_summary,
            report=persisted_report,
            created_new_report=True,
        )

    @staticmethod
    def _check_cancelled(token: CancellationToken | None) -> None:
        if token is not None and token.is_cancelled:
            raise asyncio.CancelledError("Execution cancelled during evidence/report stage.")
