import { Link, useParams } from "react-router-dom";
import { ArrowRight, FileText, Scale } from "lucide-react";
import { Bar, BarChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ExecutionSubNav } from "@/components/layout/ExecutionSubNav";
import { Button } from "@/components/ui/Button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/Card";
import { EmptyState, ErrorAlert, LoadingSkeleton } from "@/components/ui/StateViews";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { useToast } from "@/components/ui/ToastProvider";
import {
  useExecutionClaimsQuery,
  useExecutionConflictsQuery,
  useExecutionEvidenceQuery,
  useExecutionReportQuery,
  useExecutionSourcesQuery,
  useExecutionStatusQuery,
  useGenerateReportMutation,
} from "@/hooks/useResearchQueries";
import { formatPercentage } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { isTerminalExecutionStatus } from "@/lib/status";
import { ApiError } from "@/services/apiClient";

export function ResearchResultsPage() {
  const { executionId = "" } = useParams<{ executionId: string }>();
  const { t } = useI18n();
  const { pushToast } = useToast();

  const statusQuery = useExecutionStatusQuery(executionId);
  const sourcesQuery = useExecutionSourcesQuery(executionId, { limit: 1, offset: 0 });
  const evidenceQuery = useExecutionEvidenceQuery(executionId, { limit: 1, offset: 0 });
  const claimsQuery = useExecutionClaimsQuery(executionId, { limit: 50, offset: 0 });
  const conflictsQuery = useExecutionConflictsQuery(executionId, { limit: 20, offset: 0 });
  const reportQuery = useExecutionReportQuery(
    executionId,
    isTerminalExecutionStatus(statusQuery.data?.status),
  );
  const generateReportMutation = useGenerateReportMutation(executionId);

  if (statusQuery.isLoading) {
    return (
      <div className="space-y-4">
        <ExecutionSubNav executionId={executionId} />
        <LoadingSkeleton rows={4} />
      </div>
    );
  }

  if (statusQuery.isError) {
    return (
      <div className="space-y-4">
        <ExecutionSubNav executionId={executionId} />
        <ErrorAlert error={statusQuery.error} onRetry={() => void statusQuery.refetch()} />
      </div>
    );
  }

  const exec = statusQuery.data;
  if (!exec) return null;

  const terminal = isTerminalExecutionStatus(exec.status);
  const reportEnvelope = reportQuery.data;
  const report = reportEnvelope?.report;
  const quality = report?.quality_summary;

  const totalSources = quality?.total_sources ?? sourcesQuery.data?.pagination.total ?? 0;
  const totalEvidence = quality?.total_evidence_passages ?? evidenceQuery.data?.pagination.total ?? 0;
  const totalConflicts = quality?.potential_conflicts ?? conflictsQuery.data?.pagination.total ?? 0;
  const claims = claimsQuery.data?.claims ?? [];
  const unsupportedClaims =
    quality?.unsupported_claims ??
    claims.filter((c) => c.support_status === "UNSUPPORTED").length;

  const supportChart = claims.length > 0
    ? [
        {
          name: "Supported",
          count: claims.filter((c) => c.support_status === "SUPPORTED").length,
        },
        {
          name: "Partial",
          count: claims.filter((c) => c.support_status === "PARTIALLY_SUPPORTED").length,
        },
        {
          name: "Contradicted",
          count: claims.filter((c) => c.support_status === "CONTRADICTED").length,
        },
        {
          name: "Unsupported",
          count: claims.filter((c) => c.support_status === "UNSUPPORTED").length,
        },
      ]
    : [];

  return (
    <div className="space-y-6">
      <ExecutionSubNav executionId={executionId} />

      <Card>
        <CardHeader>
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <StatusBadge status={exec.status} />
              {report ? <StatusBadge status={report.status} /> : null}
            </div>
            <h1 className="text-xl font-bold text-[var(--text-primary)]">{exec.objective}</h1>
          </div>
          <div className="flex flex-wrap gap-2">
            {report ? (
              <Link to={`/research/${executionId}/report`}>
                <Button>
                  <FileText className="h-4 w-4" aria-hidden="true" />
                  {t("viewReport")}
                </Button>
              </Link>
            ) : terminal ? (
              <Button
                loading={generateReportMutation.isPending}
                onClick={() =>
                  generateReportMutation.mutate(
                    { regenerate: false },
                    {
                      onSuccess: () => pushToast("Report generated.", "success"),
                      onError: (err) =>
                        pushToast(err instanceof Error ? err.message : "Failed", "error"),
                    },
                  )
                }
              >
                <FileText className="h-4 w-4" aria-hidden="true" />
                {t("generateReport")}
              </Button>
            ) : null}
          </div>
        </CardHeader>

        <CardContent className="space-y-6">
          {/* KPI Metrics Row */}
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
            {[
              { label: "Sources", value: String(totalSources) },
              { label: "Evidence", value: String(totalEvidence) },
              {
                label: "Evidence Coverage",
                value: quality ? formatPercentage(quality.evidence_coverage_pct) : "—",
              },
              {
                label: "Valid Citations",
                value: reportEnvelope
                  ? `${reportEnvelope.citation_summary.valid_count}/${reportEnvelope.citation_summary.total_checked}`
                  : "—",
              },
              { label: "Unsupported Claims", value: String(unsupportedClaims) },
              { label: "Conflicts Detected", value: String(totalConflicts) },
            ].map((item) => (
              <div
                key={item.label}
                className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-app)] p-3.5"
              >
                <p className="text-xs text-[var(--text-muted)]">{item.label}</p>
                <p className="tabular-nums mt-1 text-xl font-bold text-[var(--text-primary)]">
                  {item.value}
                </p>
              </div>
            ))}
          </div>

          {/* Executive Summary / Partial or Missing Report Notice */}
          {report ? (
            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-5">
              <h2 className="text-sm font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                Executive Summary
              </h2>
              <p className="mt-2 text-sm leading-7 text-[var(--text-primary)]">
                {report.executive_summary}
              </p>
            </div>
          ) : reportQuery.isError &&
            reportQuery.error instanceof ApiError &&
            reportQuery.error.status === 404 ? (
            <EmptyState
              title="No Report Generated Yet"
              description={
                terminal
                  ? "Evidence and claims below reflect partial or completed execution data. Generate a report to synthesize findings."
                  : "Execution is still running. Complete results and report will appear here."
              }
            />
          ) : reportQuery.isError ? (
            <ErrorAlert error={reportQuery.error} onRetry={() => void reportQuery.refetch()} />
          ) : null}

          <div className="grid gap-6 lg:grid-cols-12">
            {/* Key Findings */}
            <div className="space-y-4 lg:col-span-7">
              <h2 className="text-base font-semibold text-[var(--text-primary)]">Key Findings</h2>
              {report && report.key_findings.length > 0 ? (
                <ul className="space-y-3">
                  {report.key_findings.map((finding) => (
                    <li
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
                      <p className="mt-2 text-sm text-[var(--text-primary)]">{finding.statement}</p>
                    </li>
                  ))}
                </ul>
              ) : claims.length > 0 ? (
                <ul className="space-y-2.5">
                  {claims.slice(0, 6).map((claim) => (
                    <li
                      key={claim.claim_id}
                      className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-app)] p-3.5"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <p className="text-sm text-[var(--text-primary)]">{claim.claim_text}</p>
                        <StatusBadge status={claim.support_status} />
                      </div>
                    </li>
                  ))}
                </ul>
              ) : (
                <EmptyState title="No Key Findings Available" description="No validated claims were recorded for this execution." />
              )}
            </div>

            {/* Chart + Conflicts + Limitations */}
            <div className="space-y-6 lg:col-span-5">
              {supportChart.length > 0 ? (
                <Card>
                  <CardHeader className="py-3">
                    <CardTitle className="text-sm">Claim Support Assessment</CardTitle>
                  </CardHeader>
                  <CardContent className="h-48 p-3">
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={supportChart}>
                        <XAxis dataKey="name" tick={{ fontSize: 11 }} />
                        <YAxis allowDecimals={false} tick={{ fontSize: 11 }} width={28} />
                        <Tooltip />
                        <Bar dataKey="count" fill="var(--accent)" radius={[4, 4, 0, 0]} />
                      </BarChart>
                    </ResponsiveContainer>
                  </CardContent>
                </Card>
              ) : null}

              <Card>
                <CardHeader>
                  <div>
                    <CardTitle className="text-sm">Conflicts & Limitations</CardTitle>
                    <CardDescription>Preserved uncertainty and source gaps</CardDescription>
                  </div>
                  <Link
                    to={`/research/${executionId}/claims`}
                    className="inline-flex items-center gap-1 text-xs font-medium text-[var(--accent-text)] hover:underline"
                  >
                    <Scale className="h-3.5 w-3.5" aria-hidden="true" />
                    Inspect all
                    <ArrowRight className="h-3 w-3" aria-hidden="true" />
                  </Link>
                </CardHeader>
                <CardContent className="space-y-3 text-sm">
                  {report && report.evidence_limitations.length > 0 ? (
                    <ul className="list-disc space-y-1 pl-5 text-xs text-[var(--text-secondary)]">
                      {report.evidence_limitations.map((lim, idx) => (
                        <li key={idx}>{lim}</li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-xs text-[var(--text-muted)]">
                      Conflicts recorded: {totalConflicts}. Use Claims & Conflicts view for side-by-side comparison.
                    </p>
                  )}
                </CardContent>
              </Card>
            </div>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
