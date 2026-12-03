import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { FileText, Search, ShieldCheck, AlertTriangle } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/Card";
import { EmptyState, ErrorAlert, LoadingSkeleton } from "@/components/ui/StateViews";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { useSavedReportsQuery } from "@/hooks/useResearchQueries";
import { formatDateTime, formatPercentage } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

export function SavedReportsPage() {
  const { locale } = useI18n();
  const [searchInput, setSearchInput] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [sortBy, setSortBy] = useState("generated_at");
  const [sortOrder, setSortOrder] = useState<"asc" | "desc">("desc");
  const [offset, setOffset] = useState(0);
  const limit = 12;

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedQuery(searchInput.trim());
      setOffset(0);
    }, 300);
    return () => window.clearTimeout(timer);
  }, [searchInput]);

  const reportsQuery = useSavedReportsQuery({
    q: debouncedQuery || undefined,
    status: statusFilter || undefined,
    sort_by: sortBy,
    sort_order: sortOrder,
    limit,
    offset,
  });

  const reports = reportsQuery.data?.reports ?? [];
  const pagination = reportsQuery.data?.pagination;

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <div>
            <CardTitle>Saved Research Reports</CardTitle>
            <CardDescription>
              Persisted structured reports generated from completed or partial research executions
            </CardDescription>
          </div>
        </CardHeader>
        <CardContent className="space-y-5">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="relative lg:col-span-2">
              <label htmlFor="reports-search" className="sr-only">
                Search saved reports
              </label>
              <Search
                className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-[var(--text-muted)]"
                aria-hidden="true"
              />
              <input
                id="reports-search"
                type="search"
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                placeholder="Search report titles or goals..."
                className="h-9 w-full rounded-lg border border-[var(--border-strong)] bg-[var(--bg-app)] pl-9 pr-3 text-sm text-[var(--text-primary)]"
              />
            </div>

            <select
              aria-label="Filter reports by status"
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value);
                setOffset(0);
              }}
              className="h-9 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-app)] px-3 text-sm text-[var(--text-primary)]"
            >
              <option value="">All report statuses</option>
              <option value="COMPLETED">Completed</option>
              <option value="COMPLETED_WITH_LIMITATIONS">Completed with Limitations</option>
              <option value="INSUFFICIENT_EVIDENCE">Insufficient Evidence</option>
              <option value="VALIDATION_FAILED">Validation Failed</option>
            </select>

            <select
              aria-label="Sort saved reports"
              value={`${sortBy}:${sortOrder}`}
              onChange={(e) => {
                const [col, ord] = e.target.value.split(":");
                if (col) setSortBy(col);
                if (ord === "asc" || ord === "desc") setSortOrder(ord);
                setOffset(0);
              }}
              className="h-9 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-app)] px-3 text-sm text-[var(--text-primary)]"
            >
              <option value="generated_at:desc">Newest generated</option>
              <option value="generated_at:asc">Oldest generated</option>
              <option value="title:asc">Title (A–Z)</option>
              <option value="status:asc">Status (A–Z)</option>
            </select>
          </div>

          {reportsQuery.isLoading ? (
            <LoadingSkeleton rows={4} />
          ) : reportsQuery.isError ? (
            <ErrorAlert error={reportsQuery.error} onRetry={() => void reportsQuery.refetch()} />
          ) : reports.length === 0 ? (
            <EmptyState
              title="No Saved Reports Yet"
              description="Run a research workflow or generate a report from a completed execution workspace."
              icon={<FileText className="h-6 w-6" aria-hidden="true" />}
              action={
                <Link to="/">
                  <Button>Start New Research</Button>
                </Link>
              }
            />
          ) : (
            <>
              <div className="grid gap-4 md:grid-cols-2">
                {reports.map((rep) => (
                  <Card key={rep.report_id} className="bg-[var(--bg-app)]">
                    <CardContent className="flex h-full flex-col justify-between p-5">
                      <div>
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <StatusBadge status={rep.status} />
                          {rep.validation_passed ? (
                            <span className="inline-flex items-center gap-1 text-xs font-medium text-[var(--status-success-fg)]">
                              <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                              Citations Valid
                            </span>
                          ) : (
                            <span className="inline-flex items-center gap-1 text-xs font-medium text-[var(--status-error-fg)]">
                              <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
                              Check Warnings
                            </span>
                          )}
                        </div>
                        <h2 className="mt-2.5 text-base font-semibold text-[var(--text-primary)]">
                          {rep.title}
                        </h2>
                        <p className="mt-1 line-clamp-2 text-xs text-[var(--text-secondary)]">
                          Goal: {rep.research_goal}
                        </p>
                      </div>

                      <div className="mt-4 space-y-3 border-t border-[var(--border-subtle)] pt-3">
                        <div className="flex flex-wrap gap-3 text-xs text-[var(--text-muted)] tabular-nums">
                          <span>Generated: {formatDateTime(rep.generated_at, locale)}</span>
                          <span>
                            Coverage: {formatPercentage(rep.quality_summary.evidence_coverage_pct)}
                          </span>
                          <span>
                            Valid Citations: {rep.citation_valid_count}/
                            {rep.citation_valid_count + rep.citation_invalid_count}
                          </span>
                        </div>
                        <div className="flex flex-wrap items-center gap-2">
                          <Link to={`/reports/${rep.report_id}`}>
                            <Button size="sm">Open Report</Button>
                          </Link>
                          <Link to={`/research/${rep.execution_id}`}>
                            <Button size="sm" variant="outline">
                              Workspace
                            </Button>
                          </Link>
                        </div>
                      </div>
                    </CardContent>
                  </Card>
                ))}
              </div>

              {pagination && pagination.total > limit ? (
                <div className="flex items-center justify-between pt-2 text-xs text-[var(--text-muted)]">
                  <span className="tabular-nums">
                    Showing {offset + 1}–{Math.min(offset + limit, pagination.total)} of{" "}
                    {pagination.total}
                  </span>
                  <div className="flex gap-2">
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={offset === 0}
                      onClick={() => setOffset(Math.max(0, offset - limit))}
                    >
                      Previous
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={!pagination.has_more}
                      onClick={() => setOffset(offset + limit)}
                    >
                      Next
                    </Button>
                  </div>
                </div>
              ) : null}
            </>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
