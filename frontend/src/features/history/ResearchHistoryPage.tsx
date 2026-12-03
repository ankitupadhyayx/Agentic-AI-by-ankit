import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { BarChart3, History, Search } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/Card";
import { EmptyState, ErrorAlert, LoadingSkeleton } from "@/components/ui/StateViews";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { useResearchHistoryQuery } from "@/hooks/useResearchQueries";
import { formatDateTime, formatDurationSeconds } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

export function ResearchHistoryPage() {
  const { locale } = useI18n();
  const [searchInput, setSearchInput] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [sortBy, setSortBy] = useState("created_at");
  const [sortOrder, setSortOrder] = useState<"asc" | "desc">("desc");
  const [offset, setOffset] = useState(0);
  const limit = 15;

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedQuery(searchInput.trim());
      setOffset(0);
    }, 300);
    return () => window.clearTimeout(timer);
  }, [searchInput]);

  const historyQuery = useResearchHistoryQuery({
    q: debouncedQuery || undefined,
    status: statusFilter || undefined,
    date_from: dateFrom ? new Date(`${dateFrom}T00:00:00Z`).toISOString() : undefined,
    date_to: dateTo ? new Date(`${dateTo}T23:59:59Z`).toISOString() : undefined,
    sort_by: sortBy,
    sort_order: sortOrder,
    limit,
    offset,
  });

  const pagination = historyQuery.data?.pagination;
  const executions = historyQuery.data?.executions ?? [];

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <div>
            <CardTitle>Research History</CardTitle>
            <CardDescription>
              Paginated execution history scoped strictly to your active session identity
            </CardDescription>
          </div>
        </CardHeader>

        <CardContent className="space-y-5">
          {/* Search & Filters */}
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
            <div className="relative lg:col-span-2">
              <label htmlFor="history-search" className="sr-only">
                Search research goals
              </label>
              <Search
                className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-[var(--text-muted)]"
                aria-hidden="true"
              />
              <input
                id="history-search"
                type="search"
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                placeholder="Search research objectives..."
                className="h-9 w-full rounded-lg border border-[var(--border-strong)] bg-[var(--bg-app)] pl-9 pr-3 text-sm text-[var(--text-primary)]"
              />
            </div>

            <select
              aria-label="Filter executions by status"
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value);
                setOffset(0);
              }}
              className="h-9 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-app)] px-3 text-sm text-[var(--text-primary)]"
            >
              <option value="">All statuses</option>
              <option value="COMPLETED">Completed</option>
              <option value="PARTIAL">Partial</option>
              <option value="RUNNING">Running</option>
              <option value="PLANNING">Planning</option>
              <option value="PENDING">Pending</option>
              <option value="VALIDATING">Validating</option>
              <option value="FAILED">Failed</option>
              <option value="CANCELLED">Cancelled</option>
            </select>

            <select
              aria-label="Sort executions"
              value={`${sortBy}:${sortOrder}`}
              onChange={(e) => {
                const [col, ord] = e.target.value.split(":");
                if (col) setSortBy(col);
                if (ord === "asc" || ord === "desc") setSortOrder(ord);
                setOffset(0);
              }}
              className="h-9 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-app)] px-3 text-sm text-[var(--text-primary)]"
            >
              <option value="created_at:desc">Newest first</option>
              <option value="created_at:asc">Oldest first</option>
              <option value="status:asc">Status (A–Z)</option>
            </select>

            <div className="flex gap-2">
              <input
                type="date"
                aria-label="Created from date"
                value={dateFrom}
                onChange={(e) => {
                  setDateFrom(e.target.value);
                  setOffset(0);
                }}
                className="h-9 w-full rounded-lg border border-[var(--border-strong)] bg-[var(--bg-app)] px-2 text-xs text-[var(--text-primary)]"
              />
              <input
                type="date"
                aria-label="Created to date"
                value={dateTo}
                onChange={(e) => {
                  setDateTo(e.target.value);
                  setOffset(0);
                }}
                className="h-9 w-full rounded-lg border border-[var(--border-strong)] bg-[var(--bg-app)] px-2 text-xs text-[var(--text-primary)]"
              />
            </div>
          </div>

          {historyQuery.isLoading ? (
            <LoadingSkeleton rows={5} />
          ) : historyQuery.isError ? (
            <ErrorAlert error={historyQuery.error} onRetry={() => void historyQuery.refetch()} />
          ) : executions.length === 0 ? (
            <EmptyState
              title="No Matching Executions"
              description="No research executions match your active session or search criteria."
              icon={<History className="h-6 w-6" aria-hidden="true" />}
              action={
                <Link to="/">
                  <Button>Start New Research</Button>
                </Link>
              }
            />
          ) : (
            <>
              <div className="overflow-x-auto rounded-xl border border-[var(--border-subtle)]">
                <table className="w-full border-collapse text-left text-sm">
                  <thead>
                    <tr className="border-b border-[var(--border-subtle)] bg-[var(--bg-elevated)] text-xs text-[var(--text-muted)]">
                      <th scope="col" className="px-4 py-3 font-semibold">Research Goal</th>
                      <th scope="col" className="px-4 py-3 font-semibold">Status</th>
                      <th scope="col" className="px-4 py-3 font-semibold">Created</th>
                      <th scope="col" className="px-4 py-3 font-semibold">Duration</th>
                      <th scope="col" className="px-4 py-3 font-semibold">Sources / Evidence</th>
                      <th scope="col" className="px-4 py-3 font-semibold text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--border-subtle)]">
                    {executions.map((item) => (
                      <tr key={item.execution_id} className="hover:bg-[var(--bg-elevated)]/60">
                        <td className="max-w-md px-4 py-3">
                          <Link
                            to={`/research/${item.execution_id}`}
                            className="line-clamp-2 font-medium text-[var(--text-primary)] hover:text-[var(--accent-text)]"
                          >
                            {item.objective}
                          </Link>
                          <p className="mt-0.5 font-mono text-[11px] text-[var(--text-muted)]">
                            {item.execution_id}
                          </p>
                        </td>
                        <td className="px-4 py-3">
                          <StatusBadge status={item.status} />
                        </td>
                        <td className="px-4 py-3 text-xs text-[var(--text-secondary)] tabular-nums whitespace-nowrap">
                          {formatDateTime(item.created_at, locale)}
                        </td>
                        <td className="px-4 py-3 text-xs text-[var(--text-secondary)] tabular-nums whitespace-nowrap">
                          {formatDurationSeconds(item.duration_seconds)}
                        </td>
                        <td className="px-4 py-3 text-xs text-[var(--text-secondary)] tabular-nums">
                          {item.source_count} sources · {item.evidence_count} evidence
                        </td>
                        <td className="px-4 py-3 text-right whitespace-nowrap">
                          <div className="inline-flex items-center gap-2">
                            <Link to={`/research/${item.execution_id}`}>
                              <Button size="sm" variant="outline">
                                Workspace
                              </Button>
                            </Link>
                            <Link to={`/research/${item.execution_id}/results`}>
                              <Button size="sm" variant="ghost">
                                <BarChart3 className="h-3.5 w-3.5" aria-hidden="true" />
                                Results
                              </Button>
                            </Link>
                            {item.has_report && item.report_id ? (
                              <Link to={`/reports/${item.report_id}`}>
                                <Button size="sm">Report</Button>
                              </Link>
                            ) : null}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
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
