import { useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  AlertTriangle,
  BookOpen,
  Check,
  Copy,
  Download,
  ExternalLink,
  Printer,
  RefreshCw,
  ShieldCheck,
  X,
} from "lucide-react";
import { ExecutionSubNav } from "@/components/layout/ExecutionSubNav";
import { Button } from "@/components/ui/Button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/Card";
import { SafeMarkdown } from "@/components/ui/SafeMarkdown";
import { EmptyState, ErrorAlert, LoadingSkeleton } from "@/components/ui/StateViews";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { useToast } from "@/components/ui/ToastProvider";
import {
  useExecutionClaimsQuery,
  useExecutionEvidenceQuery,
  useExecutionReportQuery,
  useExecutionSourcesQuery,
  useGenerateReportMutation,
  useReportByIdQuery,
} from "@/hooks/useResearchQueries";
import { formatDateTime, formatPercentage, sanitizeExternalUrl } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import type { ClaimItem, EvidenceSummaryItem, ReportCitationItem, ResearchSourceListItem } from "@/types/api";

interface CitationSelection {
  evidenceId?: string;
  sourceId?: string;
  claimId?: string;
  citation?: ReportCitationItem;
}

export function ReportViewerPage() {
  const { executionId, reportId } = useParams<{ executionId?: string; reportId?: string }>();
  const { t, locale } = useI18n();
  const { pushToast } = useToast();
  const [viewMode, setViewMode] = useState<"structured" | "markdown">("structured");
  const [selectedCitation, setSelectedCitation] = useState<CitationSelection | null>(null);
  const [copiedReport, setCopiedReport] = useState(false);

  const byExecQuery = useExecutionReportQuery(executionId ?? "", Boolean(executionId && !reportId));
  const byIdQuery = useReportByIdQuery(reportId ?? "");
  const activeQuery = reportId ? byIdQuery : byExecQuery;

  const envelope = activeQuery.data;
  const report = envelope?.report;
  const resolvedExecutionId = executionId ?? report?.execution_id ?? "";

  const sourcesQuery = useExecutionSourcesQuery(resolvedExecutionId, { limit: 100, offset: 0 });
  const evidenceQuery = useExecutionEvidenceQuery(resolvedExecutionId, { limit: 100, offset: 0 });
  const claimsQuery = useExecutionClaimsQuery(resolvedExecutionId, { limit: 100, offset: 0 });
  const regenerateMutation = useGenerateReportMutation(resolvedExecutionId);

  const sourceMap = useMemo(() => {
    const map = new Map<string, ResearchSourceListItem>();
    for (const s of sourcesQuery.data?.sources ?? []) {
      map.set(s.source_id, s);
    }
    return map;
  }, [sourcesQuery.data]);

  const evidenceMap = useMemo(() => {
    const map = new Map<string, EvidenceSummaryItem>();
    for (const e of evidenceQuery.data?.evidence ?? []) {
      map.set(e.evidence_id, e);
    }
    return map;
  }, [evidenceQuery.data]);

  const claimMap = useMemo(() => {
    const map = new Map<string, ClaimItem>();
    for (const c of claimsQuery.data?.claims ?? []) {
      map.set(c.claim_id, c);
    }
    return map;
  }, [claimsQuery.data]);

  const citationByEvidence = useMemo(() => {
    const map = new Map<string, ReportCitationItem>();
    for (const c of envelope?.citations ?? []) {
      if (c.evidence_id) {
        map.set(c.evidence_id, c);
      }
    }
    return map;
  }, [envelope?.citations]);

  if (activeQuery.isLoading) {
    return (
      <div className="space-y-4">
        {resolvedExecutionId ? <ExecutionSubNav executionId={resolvedExecutionId} /> : null}
        <LoadingSkeleton rows={6} />
      </div>
    );
  }

  if (activeQuery.isError) {
    return (
      <div className="space-y-4">
        {resolvedExecutionId ? <ExecutionSubNav executionId={resolvedExecutionId} /> : null}
        <ErrorAlert
          error={activeQuery.error}
          title="Unable to Load Research Report"
          onRetry={() => void activeQuery.refetch()}
        />
      </div>
    );
  }

  if (!envelope || !report) {
    return (
      <EmptyState
        title="No Report Found"
        description="Generate a report from a completed or partial execution workspace."
      />
    );
  }

  const handleCopyMarkdown = async () => {
    const text = report.markdown_content || `# ${report.title}\n\n${report.executive_summary}`;
    await navigator.clipboard.writeText(text);
    setCopiedReport(true);
    pushToast("Markdown report copied to clipboard.", "success");
    window.setTimeout(() => setCopiedReport(false), 2000);
  };

  const handleExportMarkdown = () => {
    const text = report.markdown_content || `# ${report.title}\n\n${report.executive_summary}`;
    const blob = new Blob([text], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `researchpilot-report-${report.report_id.slice(0, 8)}.md`;
    a.click();
    URL.revokeObjectURL(url);
    pushToast("Markdown file downloaded.", "success");
  };

  const selectedEvidence = selectedCitation?.evidenceId
    ? evidenceMap.get(selectedCitation.evidenceId)
    : undefined;
  const selectedSourceId = selectedCitation?.sourceId ?? selectedEvidence?.source_id;
  const selectedSource = selectedSourceId ? sourceMap.get(selectedSourceId) : undefined;
  const selectedClaim = selectedCitation?.claimId
    ? claimMap.get(selectedCitation.claimId)
    : selectedEvidence?.claim_ids[0]
      ? claimMap.get(selectedEvidence.claim_ids[0])
      : undefined;
  const selectedCitationCheck =
    selectedCitation?.citation ??
    (selectedCitation?.evidenceId ? citationByEvidence.get(selectedCitation.evidenceId) : undefined);

  const selectedSafeUrl = sanitizeExternalUrl(
    selectedSource?.url ?? selectedEvidence?.source_url,
  );

  return (
    <div className="space-y-6">
      {resolvedExecutionId ? <ExecutionSubNav executionId={resolvedExecutionId} /> : null}

      {/* Report Action Bar & Metadata Header */}
      <Card>
        <CardContent className="p-6">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="min-w-0 flex-1 space-y-2">
              <div className="flex flex-wrap items-center gap-2">
                <StatusBadge status={report.status} />
                {report.validation_passed ? (
                  <span className="inline-flex items-center gap-1 rounded-full border border-[var(--status-success-border)] bg-[var(--status-success-bg)] px-2.5 py-0.5 text-xs font-medium text-[var(--status-success-fg)]">
                    <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                    Citation Integrity Verified ({envelope.citation_summary.valid_count}/
                    {envelope.citation_summary.total_checked})
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 rounded-full border border-[var(--status-error-border)] bg-[var(--status-error-bg)] px-2.5 py-0.5 text-xs font-medium text-[var(--status-error-fg)]">
                    <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
                    Validation Failed ({envelope.citation_summary.invalid_count} invalid citations)
                  </span>
                )}
              </div>

              <h1 className="text-2xl font-bold tracking-tight text-[var(--text-primary)]">
                {report.title}
              </h1>
              <p className="text-sm text-[var(--text-secondary)]">Goal: {report.research_goal}</p>

              <div className="flex flex-wrap items-center gap-4 text-xs text-[var(--text-muted)] tabular-nums">
                <span>Generated: {formatDateTime(report.generated_at, locale)}</span>
                <span>
                  Model: {report.provider}
                  {report.model ? ` / ${report.model}` : ""}
                </span>
                <span>Coverage: {formatPercentage(report.quality_summary.evidence_coverage_pct)}</span>
                <span>Repair Attempts: {report.repair_attempts}</span>
              </div>
            </div>

            <div className="no-print flex flex-wrap items-center gap-2">
              <div
                role="group"
                aria-label="Report format view"
                className="inline-flex rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-0.5"
              >
                <button
                  type="button"
                  onClick={() => setViewMode("structured")}
                  aria-pressed={viewMode === "structured"}
                  className={`rounded-md px-2.5 py-1 text-xs font-medium cursor-pointer ${
                    viewMode === "structured"
                      ? "bg-[var(--bg-surface)] text-[var(--accent-text)] shadow-xs"
                      : "text-[var(--text-muted)]"
                  }`}
                >
                  Structured
                </button>
                <button
                  type="button"
                  onClick={() => setViewMode("markdown")}
                  aria-pressed={viewMode === "markdown"}
                  className={`rounded-md px-2.5 py-1 text-xs font-medium cursor-pointer ${
                    viewMode === "markdown"
                      ? "bg-[var(--bg-surface)] text-[var(--accent-text)] shadow-xs"
                      : "text-[var(--text-muted)]"
                  }`}
                >
                  Markdown
                </button>
              </div>

              <Button variant="outline" size="sm" onClick={() => void handleCopyMarkdown()}>
                {copiedReport ? (
                  <Check className="h-3.5 w-3.5" aria-hidden="true" />
                ) : (
                  <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                )}
                {t("copyReport")}
              </Button>
              <Button variant="outline" size="sm" onClick={handleExportMarkdown}>
                <Download className="h-3.5 w-3.5" aria-hidden="true" />
                {t("exportMarkdown")}
              </Button>
              <Button variant="outline" size="sm" onClick={() => window.print()}>
                <Printer className="h-3.5 w-3.5" aria-hidden="true" />
                {t("printReport")}
              </Button>
              {resolvedExecutionId ? (
                <Button
                  variant="secondary"
                  size="sm"
                  loading={regenerateMutation.isPending}
                  onClick={() =>
                    regenerateMutation.mutate(
                      { regenerate: true },
                      {
                        onSuccess: () => pushToast("Report regenerated.", "success"),
                        onError: (err) =>
                          pushToast(err instanceof Error ? err.message : "Failed", "error"),
                      },
                    )
                  }
                >
                  <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                  {t("regenerateReport")}
                </Button>
              ) : null}
            </div>
          </div>

          {!report.validation_passed && report.validation_errors.length > 0 ? (
            <div
              role="alert"
              className="mt-4 rounded-xl border border-[var(--status-error-border)] bg-[var(--status-error-bg)] p-4 text-xs text-[var(--status-error-fg)]"
            >
              <p className="font-semibold">Citation Validation Warnings (unverified citations flagged):</p>
              <ul className="mt-1 list-disc space-y-0.5 pl-4">
                {report.validation_errors.map((err, i) => (
                  <li key={i}>{err}</li>
                ))}
              </ul>
            </div>
          ) : null}
        </CardContent>
      </Card>

      {/* Main Reader Grid + Interactive Citation Drawer */}
      <div className="grid gap-6 lg:grid-cols-12">
        <div className={selectedCitation ? "space-y-6 lg:col-span-8" : "space-y-6 lg:col-span-12"}>
          {viewMode === "markdown" ? (
            <Card>
              <CardContent className="p-6 sm:p-8">
                <SafeMarkdown content={report.markdown_content || report.executive_summary} />
              </CardContent>
            </Card>
          ) : (
            <Card>
              <CardContent className="space-y-8 p-6 sm:p-8">
                {/* Executive Summary & Quality */}
                <section aria-labelledby="rep-exec-summary">
                  <h2 id="rep-exec-summary" className="text-lg font-bold text-[var(--text-primary)]">
                    Executive Summary
                  </h2>
                  <p className="mt-2 leading-7 text-[var(--text-secondary)]">
                    {report.executive_summary}
                  </p>
                </section>

                {/* Methodology & Objectives */}
                <section className="grid gap-4 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-5 md:grid-cols-2">
                  <div>
                    <h3 className="text-sm font-semibold text-[var(--text-primary)]">
                      Research Objectives
                    </h3>
                    <ul className="mt-2 list-disc space-y-1 pl-4 text-xs text-[var(--text-secondary)]">
                      {report.research_objectives.map((obj, idx) => (
                        <li key={idx}>{obj}</li>
                      ))}
                    </ul>
                  </div>
                  <div>
                    <h3 className="text-sm font-semibold text-[var(--text-primary)]">Methodology</h3>
                    <p className="mt-2 text-xs leading-6 text-[var(--text-secondary)]">
                      {report.research_methodology}
                    </p>
                  </div>
                </section>

                {/* Key Findings with Interactive Citations */}
                <section aria-labelledby="rep-findings">
                  <h2 id="rep-findings" className="text-lg font-bold text-[var(--text-primary)]">
                    Key Findings
                  </h2>
                  <div className="mt-3 space-y-3">
                    {report.key_findings.map((finding) => (
                      <div
                        key={finding.finding_id}
                        className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-app)] p-4"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-mono text-xs font-semibold text-[var(--accent-text)]">
                            {finding.finding_id}
                          </span>
                          <div className="flex items-center gap-2">
                            <StatusBadge status={finding.support_status} />
                            <StatusBadge status={finding.confidence_label} />
                          </div>
                        </div>
                        <p className="mt-2 text-sm leading-6 text-[var(--text-primary)]">
                          {finding.statement}
                        </p>
                        {finding.evidence_ids.length > 0 || finding.citation_source_ids.length > 0 ? (
                          <div className="no-print mt-3 flex flex-wrap gap-1.5">
                            {finding.evidence_ids.map((evId, idx) => {
                              const cit = citationByEvidence.get(evId);
                              const isInvalid = cit && !cit.valid;
                              return (
                                <button
                                  key={evId}
                                  type="button"
                                  onClick={() =>
                                    setSelectedCitation({
                                      evidenceId: evId,
                                      claimId: finding.claim_ids[0],
                                      sourceId: finding.citation_source_ids[idx] ?? finding.citation_source_ids[0],
                                      citation: cit,
                                    })
                                  }
                                  className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-xs font-medium cursor-pointer ${
                                    isInvalid
                                      ? "border-[var(--status-error-border)] bg-[var(--status-error-bg)] text-[var(--status-error-fg)]"
                                      : "border-[var(--border-strong)] bg-[var(--bg-surface)] text-[var(--accent-text)] hover:border-[var(--accent)]"
                                  }`}
                                >
                                  <BookOpen className="h-3 w-3" aria-hidden="true" />
                                  Citation [{idx + 1}]
                                </button>
                              );
                            })}
                          </div>
                        ) : null}
                      </div>
                    ))}
                  </div>
                </section>

                {/* Detailed Analysis */}
                {report.detailed_analysis.length > 0 ? (
                  <section aria-labelledby="rep-analysis" className="space-y-4">
                    <h2 id="rep-analysis" className="text-lg font-bold text-[var(--text-primary)]">
                      Detailed Analysis
                    </h2>
                    {report.detailed_analysis.map((sec) => (
                      <article
                        key={sec.section_id}
                        className="rounded-xl border border-[var(--border-subtle)] p-5"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <h3 className="text-base font-semibold text-[var(--text-primary)]">
                            {sec.heading}
                          </h3>
                          {sec.is_interpretation ? (
                            <span className="rounded bg-[var(--status-warn-bg)] px-2 py-0.5 text-[11px] font-medium text-[var(--status-warn-fg)]">
                              Analytical Interpretation
                            </span>
                          ) : null}
                        </div>
                        <p className="mt-2 whitespace-pre-line text-sm leading-7 text-[var(--text-secondary)]">
                          {sec.content}
                        </p>
                        {sec.evidence_ids.length > 0 ? (
                          <div className="no-print mt-3 flex flex-wrap gap-1.5">
                            {sec.evidence_ids.map((evId, idx) => (
                              <button
                                key={evId}
                                type="button"
                                onClick={() =>
                                  setSelectedCitation({
                                    evidenceId: evId,
                                    claimId: sec.claim_ids[0],
                                    sourceId: sec.citation_source_ids[idx] ?? sec.citation_source_ids[0],
                                    citation: citationByEvidence.get(evId),
                                  })
                                }
                                className="inline-flex items-center gap-1 rounded-md border border-[var(--border-strong)] bg-[var(--bg-elevated)] px-2 py-0.5 text-xs text-[var(--accent-text)] hover:border-[var(--accent)] cursor-pointer"
                              >
                                Source Evidence [{idx + 1}]
                              </button>
                            ))}
                          </div>
                        ) : null}
                      </article>
                    ))}
                  </section>
                ) : null}

                {/* Comparison Table */}
                {report.comparison_table ? (
                  <section>
                    <h2 className="text-lg font-bold text-[var(--text-primary)]">
                      {report.comparison_table.caption}
                    </h2>
                    <div className="mt-2 overflow-x-auto rounded-xl border border-[var(--border-subtle)]">
                      <table className="w-full border-collapse text-left text-xs">
                        <thead>
                          <tr className="bg-[var(--bg-elevated)]">
                            {report.comparison_table.columns.map((col, idx) => (
                              <th
                                key={idx}
                                scope="col"
                                className="border-b border-[var(--border-subtle)] px-4 py-2.5 font-semibold text-[var(--text-primary)]"
                              >
                                {col}
                              </th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {report.comparison_table.rows.map((row, rIdx) => (
                            <tr key={rIdx} className="border-b border-[var(--border-subtle)] last:border-b-0">
                              {row.map((cell, cIdx) => (
                                <td key={cIdx} className="px-4 py-2.5 text-[var(--text-secondary)]">
                                  {cell}
                                </td>
                              ))}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </section>
                ) : null}

                {/* Conflicting Information */}
                {report.conflicting_information.length > 0 ? (
                  <section aria-labelledby="rep-conflicts">
                    <h2 id="rep-conflicts" className="text-lg font-bold text-[var(--text-primary)]">
                      Conflicting Information
                    </h2>
                    <div className="mt-3 space-y-3">
                      {report.conflicting_information.map((conf) => (
                        <div
                          key={conf.conflict_id}
                          className="rounded-xl border border-[var(--status-warn-border)] bg-[var(--status-warn-bg)]/45 p-4"
                        >
                          <div className="flex flex-wrap items-center gap-2">
                            <StatusBadge status={conf.severity} />
                            <StatusBadge status={conf.resolution_status} />
                            <span className="font-mono text-xs text-[var(--text-muted)]">
                              {conf.conflict_category}
                            </span>
                          </div>
                          <p className="mt-2 text-sm text-[var(--text-primary)]">{conf.summary}</p>
                          {conf.context_notes ? (
                            <p className="mt-1 text-xs text-[var(--text-secondary)]">
                              {conf.context_notes}
                            </p>
                          ) : null}
                        </div>
                      ))}
                    </div>
                  </section>
                ) : null}

                {/* Limitations & Conclusion */}
                <section className="grid gap-6 md:grid-cols-2">
                  <div>
                    <h2 className="text-base font-bold text-[var(--text-primary)]">
                      Evidence Limitations
                    </h2>
                    {report.evidence_limitations.length > 0 ? (
                      <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-[var(--text-secondary)]">
                        {report.evidence_limitations.map((lim, i) => (
                          <li key={i}>{lim}</li>
                        ))}
                      </ul>
                    ) : (
                      <p className="mt-2 text-sm text-[var(--text-muted)]">None noted.</p>
                    )}
                  </div>
                  <div>
                    <h2 className="text-base font-bold text-[var(--text-primary)]">Conclusion</h2>
                    <p className="mt-2 text-sm leading-7 text-[var(--text-secondary)]">
                      {report.conclusion}
                    </p>
                  </div>
                </section>

                {/* References */}
                <section aria-labelledby="rep-refs">
                  <h2 id="rep-refs" className="text-lg font-bold text-[var(--text-primary)]">
                    References ({report.references.length})
                  </h2>
                  {report.references.length === 0 ? (
                    <p className="mt-2 text-sm text-[var(--text-muted)]">No source references attached.</p>
                  ) : (
                    <ol className="mt-3 space-y-2">
                      {report.references.map((ref) => {
                        const safeHref = sanitizeExternalUrl(ref.url);
                        return (
                          <li
                            key={ref.source_id}
                            className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-app)] px-3.5 py-2.5 text-sm"
                          >
                            <div className="min-w-0 flex-1">
                              <span className="mr-2 font-mono text-xs font-semibold text-[var(--accent-text)]">
                                [{ref.ref_number}]
                              </span>
                              <span className="font-medium text-[var(--text-primary)]">
                                {ref.title}
                              </span>
                              <span className="ml-2 text-xs text-[var(--text-muted)]">
                                ({ref.domain})
                              </span>
                            </div>
                            <div className="no-print flex items-center gap-2">
                              <button
                                type="button"
                                onClick={() =>
                                  setSelectedCitation({
                                    sourceId: ref.source_id,
                                    evidenceId: ref.evidence_ids[0],
                                  })
                                }
                                className="text-xs font-medium text-[var(--accent-text)] hover:underline cursor-pointer"
                              >
                                Inspect Evidence
                              </button>
                              {safeHref ? (
                                <a
                                  href={safeHref}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="inline-flex items-center gap-1 text-xs text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                                >
                                  <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                                  Open
                                </a>
                              ) : null}
                            </div>
                          </li>
                        );
                      })}
                    </ol>
                  )}
                </section>
              </CardContent>
            </Card>
          )}
        </div>

        {/* Interactive Citation & Provenance Inspector Drawer */}
        {selectedCitation ? (
          <aside
            aria-label="Citation Inspector"
            className="no-print lg:col-span-4"
          >
            <Card className="sticky top-20">
              <CardHeader>
                <div>
                  <CardTitle className="text-sm">Citation Provenance</CardTitle>
                  <CardDescription>Verified quote, source, and claim linkage</CardDescription>
                </div>
                <button
                  type="button"
                  onClick={() => setSelectedCitation(null)}
                  aria-label="Close citation inspector"
                  className="rounded p-1 text-[var(--text-muted)] hover:bg-[var(--bg-elevated)]"
                >
                  <X className="h-4 w-4" aria-hidden="true" />
                </button>
              </CardHeader>
              <CardContent className="space-y-4 text-sm">
                {selectedCitationCheck ? (
                  <div className="space-y-1.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <StatusBadge status={selectedCitationCheck.validation_status} />
                      <span className="font-mono text-[11px] text-[var(--text-muted)]">
                        {selectedCitationCheck.citation_key}
                      </span>
                    </div>
                    {selectedCitationCheck.message ? (
                      <p className="text-xs text-[var(--text-secondary)]">
                        {selectedCitationCheck.message}
                      </p>
                    ) : null}
                  </div>
                ) : null}

                {selectedEvidence ? (
                  <div className="space-y-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-3">
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-semibold text-[var(--text-primary)]">
                        Supporting Excerpt
                      </span>
                      <StatusBadge status={selectedEvidence.verification_status} />
                    </div>
                    <blockquote className="border-l-2 border-[var(--accent)] pl-2.5 text-xs italic text-[var(--text-primary)]">
                      "{selectedEvidence.exact_quote}"
                    </blockquote>
                  </div>
                ) : (
                  <p className="text-xs text-[var(--text-muted)]">
                    Select an evidence-backed citation pill to inspect its exact verbatim excerpt.
                  </p>
                )}

                {selectedClaim ? (
                  <div className="space-y-1.5 rounded-lg border border-[var(--border-subtle)] p-3">
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-semibold text-[var(--text-primary)]">
                        Associated Claim
                      </span>
                      <StatusBadge status={selectedClaim.support_status} />
                    </div>
                    <p className="text-xs text-[var(--text-secondary)]">
                      {selectedClaim.claim_text}
                    </p>
                  </div>
                ) : null}

                {selectedSource || selectedEvidence ? (
                  <div className="space-y-1.5 rounded-lg border border-[var(--border-subtle)] p-3">
                    <span className="text-xs font-semibold text-[var(--text-primary)]">Source</span>
                    <p className="text-xs font-medium text-[var(--text-primary)]">
                      {selectedSource?.title ?? selectedEvidence?.source_title}
                    </p>
                    <p className="break-all font-mono text-[11px] text-[var(--text-muted)]">
                      {selectedSource?.url ?? selectedEvidence?.source_url}
                    </p>
                    {(selectedSource?.published_at ?? selectedEvidence?.published_at) ? (
                      <p className="text-[11px] text-[var(--text-muted)]">
                        Published:{" "}
                        {formatDateTime(
                          selectedSource?.published_at ?? selectedEvidence?.published_at,
                          locale,
                        )}
                      </p>
                    ) : null}
                    <div className="mt-2 flex flex-wrap gap-2">
                      {selectedSafeUrl ? (
                        <a
                          href={selectedSafeUrl}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 rounded-md bg-[var(--accent-soft)] px-2.5 py-1 text-xs font-medium text-[var(--accent-text)]"
                        >
                          <ExternalLink className="h-3 w-3" aria-hidden="true" />
                          {t("openSource")}
                        </a>
                      ) : null}
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => {
                          const citeText = `"${selectedEvidence?.exact_quote ?? ""}" — ${
                            selectedSource?.title ?? selectedEvidence?.source_title ?? ""
                          } (${selectedSource?.url ?? selectedEvidence?.source_url ?? ""})`;
                          void navigator.clipboard.writeText(citeText);
                          pushToast("Citation copied.", "success");
                        }}
                      >
                        <Copy className="h-3 w-3" aria-hidden="true" />
                        {t("copyCitation")}
                      </Button>
                    </div>
                  </div>
                ) : null}

                {resolvedExecutionId ? (
                  <Link
                    to={`/research/${resolvedExecutionId}/sources`}
                    className="block text-xs font-medium text-[var(--accent-text)] hover:underline"
                  >
                    Open full Source Explorer →
                  </Link>
                ) : null}
              </CardContent>
            </Card>
          </aside>
        ) : null}
      </div>
    </div>
  );
}
