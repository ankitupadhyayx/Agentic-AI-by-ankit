"""Gemini-powered ReportSynthesisService with bounded citation repair and Markdown rendering."""

from collections import defaultdict
from datetime import datetime, timezone
import time
from typing import Any
from uuid import UUID

from app.evidence._llm_caller import generate_structured_bounded
from app.evidence.citation_validator import CitationValidator
from app.evidence.prompts import (
    REPORT_SYNTHESIS_SYSTEM_PROMPT,
    escape_tag_delimiters,
)
from app.evidence.schemas import (
    CitationValidationItem,
    CitationValidationStatus,
    CitationValidationSummary,
    ClaimEvidenceLinkSchema,
    ClaimRelationStance,
    ClaimSupportStatus,
    CoverageMetricsSummary,
    EvidenceRecordSchema,
    EvidenceVerificationStatus,
    LLMReportSynthesisPayload,
    ReportAnalysisSection,
    ReportComparisonTable,
    ReportConflictEntry,
    ReportFinding,
    ReportReference,
    ReportStatus,
    ResearchClaimSchema,
    ResearchConflictSchema,
    ResearchReportSchema,
)
from app.llm.base import LLMProvider
from app.llm.schemas import StructuredGenerationRequest
from app.observability.metrics import MetricsRecorder


def render_report_markdown(report: ResearchReportSchema) -> str:
    """Deterministically render a validated ResearchReportSchema into professional Markdown."""
    ref_num_by_source = {ref.source_id: ref.ref_number for ref in report.references}
    lines: list[str] = [
        f"# {report.title}",
        "",
        f"- **Report ID:** `{report.report_id}`",
        f"- **Execution ID:** `{report.execution_id}`",
        f"- **Generated At:** `{report.generated_at.isoformat()}`",
        f"- **Status:** `{report.status.value}`",
        f"- **Validation Passed:** `{report.validation_passed}` (Repair Attempts: `{report.repair_attempts}`)",
        "",
    ]

    if not report.validation_passed and report.validation_errors:
        lines.append("## Citation Validation Notices")
        for err in report.validation_errors:
            lines.append(f"- {err}")
        lines.append("")

    lines.extend(["## Executive Summary", "", report.executive_summary, ""])

    if report.research_objectives:
        lines.append("## Research Objectives")
        for obj in report.research_objectives:
            lines.append(f"- {obj}")
        lines.append("")

    lines.extend(["## Research Methodology", "", report.research_methodology, ""])

    lines.append("## Key Findings")
    if not report.key_findings:
        lines.append("No supported findings were established from verified evidence.")
    else:
        for finding in report.key_findings:
            cites = ", ".join(
                f"[S{ref_num_by_source[sid]}]"
                for sid in finding.citation_source_ids
                if sid in ref_num_by_source
            )
            cite_suffix = f" {cites}" if cites else ""
            lines.append(
                f"- **[{finding.finding_id}] ({finding.support_status.value} / Confidence: {finding.confidence_label}):** "
                f"{finding.statement}{cite_suffix}"
            )
    lines.append("")

    if report.comparison_table is not None and report.comparison_table.columns:
        lines.extend([f"## {report.comparison_table.caption}", ""])
        cols = report.comparison_table.columns
        lines.append("| " + " | ".join(cols) + " |")
        lines.append("| " + " | ".join("---" for _ in cols) + " |")
        for row in report.comparison_table.rows:
            padded = (list(row) + [""] * len(cols))[: len(cols)]
            lines.append("| " + " | ".join(c.replace("|", "\\|") for c in padded) + " |")
        lines.append("")

    lines.append("## Detailed Analysis")
    for sec in report.detailed_analysis:
        label = "Interpretation" if sec.is_interpretation else "Evidence-Backed Analysis"
        cites = ", ".join(
            f"[S{ref_num_by_source[sid]}]"
            for sid in sec.citation_source_ids
            if sid in ref_num_by_source
        )
        cite_suffix = f"\n\n*Citations:* {cites}" if cites else ""
        lines.extend([f"### {sec.heading} ({label})", "", f"{sec.content}{cite_suffix}", ""])

    lines.append("## Conflicting Information & Dissenting Evidence")
    if not report.conflicting_information:
        lines.append("No material contradictions or cross-source disagreements were detected.")
    else:
        for conflict in report.conflicting_information:
            notes = f" — *Notes:* {conflict.context_notes}" if conflict.context_notes else ""
            lines.append(
                f"- **[{conflict.conflict_category.value} | Severity: {conflict.severity.value} | "
                f"Status: {conflict.resolution_status.value}]:** {conflict.summary}{notes}"
            )
    lines.append("")

    lines.append("## Evidence Limitations & Coverage Gaps")
    if not report.evidence_limitations:
        lines.append("No critical source extraction or evidence coverage limitations noted.")
    else:
        for lim in report.evidence_limitations:
            lines.append(f"- {lim}")
    lines.append("")

    q = report.quality_summary
    lines.extend(
        [
            "## Research Quality & Coverage Summary",
            "",
            "| Metric | Value |",
            "|---|---|",
            f"| Total Sources | {q.total_sources} |",
            f"| Extracted Sources | {q.extracted_sources} |",
            f"| Failed Source Extractions | {q.failed_extraction_sources} |",
            f"| Verified Evidence Passages | {q.verified_evidence_passages} |",
            f"| Duplicate Passages Removed | {q.duplicate_evidence_removed} |",
            f"| Total Claims | {q.total_claims} |",
            f"| Supported / Partially Supported | {q.supported_claims} / {q.partially_supported_claims} |",
            f"| Contradicted / Unsupported / Insufficient | {q.contradicted_claims} / {q.unsupported_claims} / {q.insufficient_evidence_claims} |",
            f"| Valid / Invalid Citations | {q.valid_citations} / {q.invalid_citations} |",
            f"| Potential / Unresolved Conflicts | {q.potential_conflicts} / {q.unresolved_conflicts} |",
            f"| Evidence Coverage | {q.evidence_coverage_pct:.2f}% |",
            f"| Average Evidence Quality | {q.average_evidence_quality:.2f} |",
            "",
        ]
    )

    lines.extend(["## Conclusion", "", report.conclusion, ""])

    if report.further_research_suggestions:
        lines.append("## Further Research Suggestions")
        for suggestion in report.further_research_suggestions:
            lines.append(f"- {suggestion}")
        lines.append("")

    lines.append("## References")
    if not report.references:
        lines.append("No validated evidence-backed references were available.")
    else:
        for ref in report.references:
            pub = ref.published_at.date().isoformat() if ref.published_at else "date unknown"
            lines.append(
                f"- **[S{ref.ref_number}]** {ref.title} — {ref.canonical_url} "
                f"(`{ref.domain}`, published: `{pub}`, retrieved: `{ref.retrieved_at.date().isoformat()}`)"
            )
    lines.append("")
    return "\n".join(lines)


class ReportSynthesisResult:
    """Synthesized report coupled with strict post-synthesis citation validation telemetry."""

    def __init__(
        self,
        *,
        report: ResearchReportSchema,
        citation_summary: CitationValidationSummary,
        duration_ms: float,
    ) -> None:
        self.report = report
        self.citation_summary = citation_summary
        self.duration_ms = duration_ms


class ReportSynthesisService:
    """Generates and validates evidence-grounded reports using shared LLMProvider & CitationValidator."""

    def __init__(
        self,
        *,
        llm_provider: LLMProvider | None,
        citation_validator: CitationValidator | None = None,
        max_repair_attempts: int = 1,
        max_output_tokens: int = 4096,
        metrics: MetricsRecorder | None = None,
    ) -> None:
        self._llm_provider = llm_provider
        self._citation_validator = citation_validator or CitationValidator()
        self._max_repair_attempts = max(0, max_repair_attempts)
        self._max_output_tokens = max_output_tokens
        self._metrics = metrics

    async def synthesize_report(
        self,
        *,
        execution_id: UUID,
        objective: str,
        plan_summary: str | None,
        sources_by_id: dict[UUID, Any],
        evidence_items: list[EvidenceRecordSchema],
        claims: list[ResearchClaimSchema],
        claim_links: list[ClaimEvidenceLinkSchema],
        conflicts: list[ResearchConflictSchema],
        coverage: CoverageMetricsSummary,
        collection_limitations: list[str] | None = None,
    ) -> ReportSynthesisResult:
        """Synthesize a report strictly grounded in verified evidence with bounded citation repair."""
        start = time.perf_counter()
        verified_ev = [
            ev
            for ev in evidence_items
            if ev.execution_id == execution_id
            and ev.verification_status == EvidenceVerificationStatus.VERIFIED
            and ev.source_id in sources_by_id
        ]
        ev_by_id = {ev.evidence_id: ev for ev in verified_ev}
        claims_by_id = {c.claim_id: c for c in claims if c.execution_id == execution_id}
        accepted_pairs = {
            (l.claim_id, l.evidence_id)
            for l in claim_links
            if l.execution_id == execution_id
            and l.claim_id in claims_by_id
            and l.evidence_id in ev_by_id
            and l.stance != ClaimRelationStance.NEUTRAL_CONTEXT
        }

        if not verified_ev:
            report = self._build_insufficient_evidence_report(
                execution_id=execution_id,
                objective=objective,
                plan_summary=plan_summary,
                conflicts=conflicts,
                coverage=coverage,
                collection_limitations=collection_limitations or [],
            )
            validation = self._citation_validator.validate_report(
                execution_id=execution_id,
                report=report,
                sources_by_id=sources_by_id,
                evidence_by_id=ev_by_id,
                claims_by_id=claims_by_id,
                accepted_claim_evidence_pairs=accepted_pairs,
            )
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            if self._metrics is not None:
                self._metrics.record_report_synthesis(
                    duration_ms=duration_ms,
                    validation_failed=(not validation.all_valid),
                    repair_retries=0,
                )
            return ReportSynthesisResult(
                report=report,
                citation_summary=validation,
                duration_ms=duration_ms,
            )

        alias_ev: dict[str, UUID] = {}
        alias_by_ev_id: dict[UUID, str] = {}
        for idx, ev in enumerate(verified_ev, start=1):
            alias = f"EV_{idx}"
            alias_ev[alias] = ev.evidence_id
            alias_by_ev_id[ev.evidence_id] = alias

        alias_cl: dict[str, UUID] = {}
        alias_by_cl_id: dict[UUID, str] = {}
        for idx, cl in enumerate(claims_by_id.values(), start=1):
            alias = f"CL_{idx}"
            alias_cl[alias] = cl.claim_id
            alias_by_cl_id[cl.claim_id] = alias

        base_prompt = self._build_synthesis_user_prompt(
            objective=objective,
            plan_summary=plan_summary,
            verified_ev=verified_ev,
            claims=list(claims_by_id.values()),
            conflicts=conflicts,
            coverage=coverage,
            alias_by_ev_id=alias_by_ev_id,
            alias_by_cl_id=alias_by_cl_id,
            collection_limitations=collection_limitations or [],
        )

        repair_feedback: str | None = None
        final_report: ResearchReportSchema | None = None
        final_validation: CitationValidationSummary | None = None
        repairs_run = 0

        for attempt in range(self._max_repair_attempts + 1):
            user_prompt = base_prompt
            if repair_feedback:
                user_prompt = f"{base_prompt}\n\nCITATION REPAIR REQUIRED:\n{repair_feedback}"

            request = StructuredGenerationRequest(
                system_instruction=REPORT_SYNTHESIS_SYSTEM_PROMPT,
                user_content=user_prompt,
                temperature=0.0,
                max_output_tokens=self._max_output_tokens,
            )
            llm_response = await generate_structured_bounded(
                llm_provider=self._llm_provider,
                request=request,
                response_schema=LLMReportSynthesisPayload,
                max_retries=1,
                metrics=self._metrics,
                stage_label="report_synthesis",
            )

            candidate_report, unresolved_ref_items = self._materialize_report(
                execution_id=execution_id,
                objective=objective,
                payload=llm_response.parsed,
                provider=llm_response.provider,
                model=llm_response.model,
                repair_attempts=attempt,
                sources_by_id=sources_by_id,
                ev_by_id=ev_by_id,
                claims_by_id=claims_by_id,
                conflicts=conflicts,
                coverage=coverage,
                alias_ev=alias_ev,
                alias_cl=alias_cl,
                collection_limitations=collection_limitations or [],
            )

            structural_validation = self._citation_validator.validate_report(
                execution_id=execution_id,
                report=candidate_report,
                sources_by_id=sources_by_id,
                evidence_by_id=ev_by_id,
                claims_by_id=claims_by_id,
                accepted_claim_evidence_pairs=accepted_pairs,
            )
            combined_items = list(unresolved_ref_items) + list(structural_validation.results)
            valid_c = sum(1 for r in combined_items if r.valid)
            invalid_c = len(combined_items) - valid_c
            validation = CitationValidationSummary(
                total_checked=len(combined_items),
                valid_count=valid_c,
                invalid_count=invalid_c,
                results=combined_items,
                all_valid=(invalid_c == 0),
            )

            final_report = candidate_report
            final_validation = validation
            if validation.all_valid:
                break

            if attempt < self._max_repair_attempts:
                repairs_run += 1
                err_lines = [
                    f"- [{r.status.value}] {r.citation_key}: {r.message}"
                    for r in validation.results
                    if not r.valid
                ]
                repair_feedback = (
                    "Fix ONLY the invalid citations/references listed below using supplied valid EV_* and CL_* aliases. "
                    "Do not invent IDs or unsupported factual findings.\n" + "\n".join(err_lines[:20])
                )

        assert final_report is not None and final_validation is not None
        if not final_validation.all_valid:
            final_report.status = ReportStatus.VALIDATION_FAILED
            final_report.validation_passed = False
            final_report.validation_errors = [
                f"{r.status.value}: {r.message}"
                for r in final_validation.results
                if not r.valid
            ]
        final_report.markdown_content = render_report_markdown(final_report)

        duration_ms = round((time.perf_counter() - start) * 1000, 2)
        if self._metrics is not None:
            self._metrics.record_report_synthesis(
                duration_ms=duration_ms,
                validation_failed=(not final_validation.all_valid),
                repair_retries=repairs_run,
            )

        return ReportSynthesisResult(
            report=final_report,
            citation_summary=final_validation,
            duration_ms=duration_ms,
        )

    def _build_insufficient_evidence_report(
        self,
        *,
        execution_id: UUID,
        objective: str,
        plan_summary: str | None,
        conflicts: list[ResearchConflictSchema],
        coverage: CoverageMetricsSummary,
        collection_limitations: list[str],
    ) -> ResearchReportSchema:
        limitations = list(collection_limitations)
        limitations.append(
            "Insufficient verified evidence was extracted from retrieved sources to substantiate factual claims."
        )
        if coverage.failed_extraction_sources > 0:
            limitations.append(
                f"{coverage.failed_extraction_sources} source(s) failed content extraction."
            )

        report = ResearchReportSchema(
            execution_id=execution_id,
            research_goal=objective,
            title=f"Research Report (Insufficient Evidence): {objective[:160]}",
            status=ReportStatus.INSUFFICIENT_EVIDENCE,
            provider=self._llm_provider.provider_name if self._llm_provider else "deterministic",
            model=self._llm_provider.model_name if self._llm_provider else None,
            validation_passed=True,
            validation_errors=[],
            repair_attempts=0,
            executive_summary=(
                f"Evidence collection for research goal '{objective}' yielded zero verified source passages. "
                "No factual claims can be asserted as supported without external source corroboration."
            ),
            research_objectives=[objective],
            research_methodology=(
                f"Executed multi-stage retrieval and SSRF-safe extraction. "
                f"Plan context: {plan_summary or 'Standard retrieval pipeline'}. "
                f"Total sources inspected: {coverage.total_sources}; extracted: {coverage.extracted_sources}."
            ),
            key_findings=[
                ReportFinding(
                    finding_id="F1",
                    statement=(
                        "Available retrieved sources did not provide verifiable extracted text sufficient "
                        "to substantiate conclusions for this objective."
                    ),
                    claim_ids=[],
                    evidence_ids=[],
                    citation_source_ids=[],
                    support_status=ClaimSupportStatus.INSUFFICIENT_EVIDENCE,
                    confidence_label="INSUFFICIENT",
                )
            ],
            detailed_analysis=[
                ReportAnalysisSection(
                    section_id="S1",
                    heading="Evidence Gap Assessment",
                    content=(
                        f"Out of {coverage.total_sources} retrieved source(s), "
                        f"{coverage.extracted_sources} yielded readable text and "
                        f"{coverage.failed_extraction_sources} failed extraction. "
                        "Because ResearchPilot prohibits fabricating citations or guessing missing evidence, "
                        "no unsupported factual narrative was generated."
                    ),
                    claim_ids=[],
                    evidence_ids=[],
                    citation_source_ids=[],
                    is_interpretation=False,
                )
            ],
            comparison_table=None,
            conflicting_information=[
                ReportConflictEntry(
                    conflict_id=cf.conflict_id,
                    summary=cf.description,
                    conflict_category=cf.conflict_category,
                    severity=cf.severity,
                    resolution_status=cf.resolution_status,
                    side_a_evidence_ids=cf.side_a_evidence_ids,
                    side_b_evidence_ids=cf.side_b_evidence_ids,
                    context_notes=cf.resolution_notes,
                )
                for cf in conflicts
            ],
            evidence_limitations=limitations,
            conclusion=(
                "Conclusion deferred: expand search queries to accessible authoritative sources before drawing findings."
            ),
            further_research_suggestions=[
                "Broaden or refine search queries to target authoritative accessible documentation.",
                "Inspect failed source extraction reasons and retry accessible mirrors if appropriate.",
            ],
            references=[],
            quality_summary=coverage,
        )
        report.markdown_content = render_report_markdown(report)
        return report

    def _materialize_report(
        self,
        *,
        execution_id: UUID,
        objective: str,
        payload: LLMReportSynthesisPayload,
        provider: str,
        model: str | None,
        repair_attempts: int,
        sources_by_id: dict[UUID, Any],
        ev_by_id: dict[UUID, EvidenceRecordSchema],
        claims_by_id: dict[UUID, ResearchClaimSchema],
        conflicts: list[ResearchConflictSchema],
        coverage: CoverageMetricsSummary,
        alias_ev: dict[str, UUID],
        alias_cl: dict[str, UUID],
        collection_limitations: list[str],
    ) -> tuple[ResearchReportSchema, list[CitationValidationItem]]:
        unresolved_items: list[CitationValidationItem] = []

        def resolve_ev_list(refs: list[str], key_ctx: str) -> list[UUID]:
            out: list[UUID] = []
            seen: set[UUID] = set()
            for raw in refs:
                cleaned = raw.strip()
                if cleaned in alias_ev:
                    uid = alias_ev[cleaned]
                else:
                    try:
                        uid = UUID(cleaned)
                    except ValueError:
                        unresolved_items.append(
                            CitationValidationItem(
                                citation_key=f"{key_ctx}:bad_ev:{cleaned}",
                                target_type="REPORT_FINDING"
                                if key_ctx.startswith("finding:")
                                else "REPORT_SECTION",
                                status=CitationValidationStatus.INVALID_EVIDENCE,
                                valid=False,
                                message=f"Unrecognized evidence alias '{cleaned}' in {key_ctx}.",
                            )
                        )
                        continue
                if uid not in seen:
                    seen.add(uid)
                    out.append(uid)
            return out

        def resolve_cl_list(refs: list[str], key_ctx: str) -> list[UUID]:
            out: list[UUID] = []
            seen: set[UUID] = set()
            for raw in refs:
                cleaned = raw.strip()
                if cleaned in alias_cl:
                    uid = alias_cl[cleaned]
                else:
                    try:
                        uid = UUID(cleaned)
                    except ValueError:
                        unresolved_items.append(
                            CitationValidationItem(
                                citation_key=f"{key_ctx}:bad_claim:{cleaned}",
                                target_type="REPORT_FINDING"
                                if key_ctx.startswith("finding:")
                                else "REPORT_SECTION",
                                status=CitationValidationStatus.INVALID_EVIDENCE,
                                valid=False,
                                message=f"Unrecognized claim alias '{cleaned}' in {key_ctx}.",
                            )
                        )
                        continue
                if uid not in seen:
                    seen.add(uid)
                    out.append(uid)
            return out

        source_ev_usage: dict[UUID, list[UUID]] = defaultdict(list)

        findings: list[ReportFinding] = []
        for idx, item in enumerate(payload.key_findings, start=1):
            fid = f"F{idx}"
            ev_ids = resolve_ev_list(item.evidence_refs, f"finding:{fid}")
            cl_ids = resolve_cl_list(item.claim_refs, f"finding:{fid}")
            src_ids: list[UUID] = []
            for eid in ev_ids:
                ev = ev_by_id.get(eid)
                if ev is not None:
                    if ev.source_id not in src_ids:
                        src_ids.append(ev.source_id)
                    if eid not in source_ev_usage[ev.source_id]:
                        source_ev_usage[ev.source_id].append(eid)

            # Determine confidence label cleanly from backing claims rather than trusting LLM guess
            conf_label = self._derive_confidence_label(cl_ids, item.support_status, claims_by_id)
            findings.append(
                ReportFinding(
                    finding_id=fid,
                    statement=item.statement,
                    claim_ids=cl_ids,
                    evidence_ids=ev_ids,
                    citation_source_ids=src_ids,
                    support_status=item.support_status,
                    confidence_label=conf_label,
                )
            )

        sections: list[ReportAnalysisSection] = []
        for idx, sec in enumerate(payload.detailed_analysis, start=1):
            sid = f"S{idx}"
            ev_ids = resolve_ev_list(sec.evidence_refs, f"section:{sid}")
            cl_ids = resolve_cl_list(sec.claim_refs, f"section:{sid}")
            src_ids: list[UUID] = []
            for eid in ev_ids:
                ev = ev_by_id.get(eid)
                if ev is not None:
                    if ev.source_id not in src_ids:
                        src_ids.append(ev.source_id)
                    if eid not in source_ev_usage[ev.source_id]:
                        source_ev_usage[ev.source_id].append(eid)
            sections.append(
                ReportAnalysisSection(
                    section_id=sid,
                    heading=sec.heading,
                    content=sec.content,
                    claim_ids=cl_ids,
                    evidence_ids=ev_ids,
                    citation_source_ids=src_ids,
                    is_interpretation=sec.is_interpretation,
                )
            )

        comp_table: ReportComparisonTable | None = None
        if payload.comparison_table is not None:
            t_ev_ids = resolve_ev_list(payload.comparison_table.evidence_refs, "table:T1")
            for eid in t_ev_ids:
                ev = ev_by_id.get(eid)
                if ev is not None and eid not in source_ev_usage[ev.source_id]:
                    source_ev_usage[ev.source_id].append(eid)
            comp_table = ReportComparisonTable(
                caption=payload.comparison_table.caption,
                columns=payload.comparison_table.columns,
                rows=payload.comparison_table.rows,
                evidence_ids=t_ev_ids,
            )

        # Build authoritative references strictly from persisted ResearchSourceRecords
        references: list[ReportReference] = []
        ref_counter = 0
        for source_id, used_ev_ids in source_ev_usage.items():
            src = sources_by_id.get(source_id)
            if src is None or src.execution_id != execution_id:
                continue
            ref_counter += 1
            references.append(
                ReportReference(
                    ref_number=ref_counter,
                    source_id=src.id,
                    title=src.extracted_title or src.title,
                    url=src.url,
                    canonical_url=src.canonical_url,
                    domain=src.domain,
                    published_at=src.published_at,
                    retrieved_at=src.retrieved_at,
                    evidence_ids=used_ev_ids,
                )
            )

        # Merge honest system limitations alongside model-noted limitations (preserving unsupported claims)
        merged_limitations: list[str] = list(dict.fromkeys(
            list(collection_limitations) + list(payload.evidence_limitations)
        ))
        unsupported_claims = [
            c
            for c in claims_by_id.values()
            if c.support_status
            in {ClaimSupportStatus.UNSUPPORTED, ClaimSupportStatus.INSUFFICIENT_EVIDENCE}
        ]
        if unsupported_claims:
            merged_limitations.append(
                f"{len(unsupported_claims)} claim(s) lacked sufficient verified evidence and are explicitly excluded from verified support."
            )
        if conflicts:
            merged_limitations.append(
                f"{len(conflicts)} conflict/disagreement record(s) identified across retrieved sources; unresolved differences are preserved below."
            )

        has_limitations = bool(
            unsupported_claims
            or coverage.contradicted_claims > 0
            or coverage.unresolved_conflicts > 0
            or coverage.failed_extraction_sources > 0
            or collection_limitations
        )
        initial_status = (
            ReportStatus.COMPLETED_WITH_LIMITATIONS
            if has_limitations
            else ReportStatus.COMPLETED
        )

        report = ResearchReportSchema(
            execution_id=execution_id,
            research_goal=objective,
            title=payload.title,
            generated_at=datetime.now(timezone.utc),
            status=initial_status,
            provider=provider,
            model=model,
            validation_passed=True,
            validation_errors=[],
            repair_attempts=repair_attempts,
            executive_summary=payload.executive_summary,
            research_objectives=payload.research_objectives,
            research_methodology=payload.research_methodology,
            key_findings=findings,
            detailed_analysis=sections,
            comparison_table=comp_table,
            conflicting_information=[
                ReportConflictEntry(
                    conflict_id=cf.conflict_id,
                    summary=cf.description,
                    conflict_category=cf.conflict_category,
                    severity=cf.severity,
                    resolution_status=cf.resolution_status,
                    side_a_evidence_ids=cf.side_a_evidence_ids,
                    side_b_evidence_ids=cf.side_b_evidence_ids,
                    context_notes=cf.resolution_notes,
                )
                for cf in conflicts
            ],
            evidence_limitations=merged_limitations,
            conclusion=payload.conclusion,
            further_research_suggestions=payload.further_research_suggestions,
            references=references,
            quality_summary=coverage,
        )
        return report, unresolved_items

    @staticmethod
    def _derive_confidence_label(
        claim_ids: list[UUID],
        support_status: ClaimSupportStatus,
        claims_by_id: dict[UUID, ResearchClaimSchema],
    ):
        if support_status in {ClaimSupportStatus.UNSUPPORTED, ClaimSupportStatus.INSUFFICIENT_EVIDENCE}:
            return "INSUFFICIENT"
        labels = [claims_by_id[cid].confidence_label for cid in claim_ids if cid in claims_by_id]
        if not labels:
            return "LOW"
        if "LOW" in labels or "INSUFFICIENT" in labels:
            return "LOW"
        if "HIGH" in labels and all(l in {"HIGH", "MEDIUM"} for l in labels):
            return "HIGH"
        return "MEDIUM"

    @staticmethod
    def _build_synthesis_user_prompt(
        *,
        objective: str,
        plan_summary: str | None,
        verified_ev: list[EvidenceRecordSchema],
        claims: list[ResearchClaimSchema],
        conflicts: list[ResearchConflictSchema],
        coverage: CoverageMetricsSummary,
        alias_by_ev_id: dict[UUID, str],
        alias_by_cl_id: dict[UUID, str],
        collection_limitations: list[str],
    ) -> str:
        ev_blocks: list[str] = []
        for ev in verified_ev:
            alias = alias_by_ev_id[ev.evidence_id]
            pub = ev.published_at.date().isoformat() if ev.published_at else "unknown"
            ev_blocks.append(
                f"[{alias}] source_domain={ev.domain}, published={pub}, quality={ev.quality_score:.2f}\n"
                f"QUOTE: {ev.exact_quote[:650]}"
            )

        claim_blocks: list[str] = []
        for cl in claims:
            alias = alias_by_cl_id[cl.claim_id]
            ev_refs = [alias_by_ev_id[eid] for eid in cl.evidence_ids if eid in alias_by_ev_id]
            claim_blocks.append(
                f"[{alias}] status={cl.support_status.value}, confidence={cl.confidence_label}, "
                f"conflict={cl.conflict_status}, evidence_refs={ev_refs}\nTEXT: {cl.claim_text}"
            )

        conflict_blocks: list[str] = []
        for idx, cf in enumerate(conflicts, start=1):
            a_refs = [alias_by_ev_id.get(eid, str(eid)) for eid in cf.side_a_evidence_ids]
            b_refs = [alias_by_ev_id.get(eid, str(eid)) for eid in cf.side_b_evidence_ids]
            conflict_blocks.append(
                f"[CF_{idx}] {cf.conflict_category.value} ({cf.resolution_status.value}): {cf.description} "
                f"| Side A: {a_refs} vs Side B: {b_refs}"
            )

        context_text = (
            f"PLAN SUMMARY: {plan_summary or 'N/A'}\n"
            f"COVERAGE STATS: sources={coverage.total_sources}, extracted={coverage.extracted_sources}, "
            f"failed_extractions={coverage.failed_extraction_sources}, verified_evidence={coverage.verified_evidence_passages}, "
            f"evidence_coverage_pct={coverage.evidence_coverage_pct:.2f}%\n"
            f"COLLECTION LIMITATIONS: {collection_limitations or ['None']}\n\n"
            "VALIDATED CLAIMS:\n"
            + ("\n".join(claim_blocks) if claim_blocks else "None")
            + "\n\nDETECTED CONFLICTS:\n"
            + ("\n".join(conflict_blocks) if conflict_blocks else "None")
            + "\n\nVERIFIED EVIDENCE PASSAGES:\n"
            + "\n\n".join(ev_blocks)
        )

        safe_obj = escape_tag_delimiters(objective, "untrusted_objective")
        safe_ctx = escape_tag_delimiters(context_text, "untrusted_evidence_data")
        return (
            "Synthesize an evidence-grounded structured research report using ONLY the supplied CL_* and EV_* references.\n\n"
            f"<untrusted_objective>\n{safe_obj}\n</untrusted_objective>\n\n"
            f"<untrusted_evidence_data>\n{safe_ctx}\n</untrusted_evidence_data>"
        )
