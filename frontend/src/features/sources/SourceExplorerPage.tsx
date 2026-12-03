import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { BookOpen, ExternalLink, Search, X } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { ExecutionSubNav } from "@/components/layout/ExecutionSubNav";
import { Button } from "@/components/ui/Button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/Card";
import { EmptyState, ErrorAlert, LoadingSkeleton } from "@/components/ui/StateViews";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { queryKeys, useExecutionEvidenceQuery, useExecutionSourcesQuery } from "@/hooks/useResearchQueries";
import { useAuth } from "@/lib/auth";
import { formatDateTime, sanitizeExternalUrl } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { researchApi } from "@/services/researchApi";

export function SourceExplorerPage() {
  const { executionId = "" } = useParams<{ executionId: string }>();
  const { locale } = useI18n();
  const { getAuthHeaders } = useAuth();

  const [searchInput, setSearchInput] = useState("");
  const [domainFilter, setDomainFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [sortBy, setSortBy] = useState("final_score");
  const [sortOrder, setSortOrder] = useState<"asc" | "desc">("desc");
  const [offset, setOffset] = useState(0);
  const [selectedSourceId, setSelectedSourceId] = useState<string | null>(null);
  const limit = 12;

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDomainFilter(searchInput.trim());
      setOffset(0);
    }, 300);
    return () => window.clearTimeout(timer);
  }, [searchInput]);

  const sourcesQuery = useExecutionSourcesQuery(executionId, {
    domain: domainFilter.includes(".") ? domainFilter : undefined,
    extraction_status: statusFilter || undefined,
    sort_by: sortBy,
    sort_order: sortOrder,
    limit,
    offset,
  });

  const detailQuery = useQuery({
    queryKey: queryKeys.sourceDetail(executionId, selectedSourceId ?? "", "detail"),
    queryFn: ({ signal }) =>
      researchApi.getSourceDetail(executionId, selectedSourceId!, getAuthHeaders(), signal),
    enabled: Boolean(executionId && selectedSourceId),
  });

  const linkedEvidenceQuery = useExecutionEvidenceQuery(executionId, {
    source_id: selectedSourceId ?? undefined,
    limit: 20,
    offset: 0,
  });

  const allSources = sourcesQuery.data?.sources ?? [];
  const filteredSources =
    domainFilter && !domainFilter.includes(".")
      ? allSources.filter(
          (s) =>
            s.title.toLowerCase().includes(domainFilter.toLowerCase()) ||
            s.domain.toLowerCase().includes(domainFilter.toLowerCase()) ||
            s.snippet.toLowerCase().includes(domainFilter.toLowerCase()),
        )
      : allSources;

  const pagination = sourcesQuery.data?.pagination;

  return (
    <div className="space-y-6">
      <ExecutionSubNav executionId={executionId} />

      <Card>
        <CardHeader>
          <div>
            <CardTitle>Source Explorer</CardTitle>
            <CardDescription>
              Ranked, deduplicated web sources discovered and extracted for this execution
            </CardDescription>
          </div>
        </CardHeader>

        <CardContent className="space-y-5">
          {/* Controls */}
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="relative">
              <label htmlFor="source-search" className="sr-only">
                Search sources or filter domain
              </label>
              <Search
                className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-[var(--text-muted)]"
                aria-hidden="true"
              />
              <input
                id="source-search"
                type="search"
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                placeholder="Filter by domain or title..."
                className="h-9 w-full rounded-lg border border-[var(--border-strong)] bg-[var(--bg-app)] pl-9 pr-3 text-sm text-[var(--text-primary)]"
              />
            </div>

            <div>
              <label htmlFor="source-status-filter" className="sr-only">
                Extraction status
              </label>
              <select
                id="source-status-filter"
                value={statusFilter}
                onChange={(e) => {
                  setStatusFilter(e.target.value);
                  setOffset(0);
                }}
                className="h-9 w-full rounded-lg border border-[var(--border-strong)] bg-[var(--bg-app)] px-3 text-sm text-[var(--text-primary)]"
              >
                <option value="">All extraction statuses</option>
                <option value="EXTRACTED">Extracted</option>
                <option value="NOT_EXTRACTED">Not Extracted</option>
                <option value="FAILED">Failed</option>
              </select>
            </div>

            <div>
              <label htmlFor="source-sort-by" className="sr-only">
                Sort sources by
              </label>
              <select
                id="source-sort-by"
                value={sortBy}
                onChange={(e) => setSortBy(e.target.value)}
                className="h-9 w-full rounded-lg border border-[var(--border-strong)] bg-[var(--bg-app)] px-3 text-sm text-[var(--text-primary)]"
              >
                <option value="final_score">Overall Rank Score</option>
                <option value="relevance_score">Relevance Score</option>
                <option value="quality_score">Quality Score</option>
                <option value="freshness_score">Freshness Score</option>
                <option value="published_at">Published Date</option>
                <option value="created_at">Retrieved Date</option>
              </select>
            </div>

            <div>
              <label htmlFor="source-sort-order" className="sr-only">
                Sort direction
              </label>
              <select
                id="source-sort-order"
                value={sortOrder}
                onChange={(e) => setSortOrder(e.target.value as "asc" | "desc")}
                className="h-9 w-full rounded-lg border border-[var(--border-strong)] bg-[var(--bg-app)] px-3 text-sm text-[var(--text-primary)]"
              >
                <option value="desc">Descending</option>
                <option value="asc">Ascending</option>
              </select>
            </div>
          </div>

          {sourcesQuery.isLoading ? (
            <LoadingSkeleton rows={4} />
          ) : sourcesQuery.isError ? (
            <ErrorAlert error={sourcesQuery.error} onRetry={() => void sourcesQuery.refetch()} />
          ) : filteredSources.length === 0 ? (
            <EmptyState
              title="No Sources Found"
              description="Try clearing search filters or wait for search tasks to complete."
              icon={<BookOpen className="h-6 w-6" aria-hidden="true" />}
            />
          ) : (
            <div className="grid gap-6 lg:grid-cols-12">
              <div className={selectedSourceId ? "space-y-3 lg:col-span-7" : "space-y-3 lg:col-span-12"}>
                {filteredSources.map((src) => {
                  const safeUrl = sanitizeExternalUrl(src.url);
                  const active = selectedSourceId === src.source_id;
                  return (
                    <div
                      key={src.source_id}
                      className={`rounded-xl border p-4 transition-colors ${
                        active
                          ? "border-[var(--accent)] bg-[var(--accent-soft)]/35"
                          : "border-[var(--border-subtle)] bg-[var(--bg-app)]"
                      }`}
                    >
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-2 text-xs text-[var(--text-muted)]">
                            <span className="font-mono font-medium text-[var(--text-secondary)]">
                              {src.domain}
                            </span>
                            <span>·</span>
                            <span>{src.provider}</span>
                            {src.published_at ? (
                              <>
                                <span>·</span>
                                <span>Published: {formatDateTime(src.published_at, locale)}</span>
                              </>
                            ) : null}
                          </div>
                          <h2 className="mt-1 text-sm font-semibold text-[var(--text-primary)]">
                            {src.title}
                          </h2>
                        </div>
                        <StatusBadge status={src.extraction_status} />
                      </div>

                      <p className="mt-2 line-clamp-2 text-xs text-[var(--text-secondary)]">
                        {src.snippet}
                      </p>

                      {src.extraction_error_message ? (
                        <p className="mt-2 rounded bg-[var(--status-error-bg)] px-2.5 py-1 text-xs text-[var(--status-error-fg)]">
                          {src.extraction_error_code ? `${src.extraction_error_code}: ` : ""}
                          {src.extraction_error_message}
                        </p>
                      ) : null}

                      <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
                        <div className="flex flex-wrap gap-3 text-[11px] text-[var(--text-muted)] tabular-nums">
                          <span>Final: {(src.scores.final_score * 100).toFixed(0)}%</span>
                          <span>Relevance: {(src.scores.relevance_score * 100).toFixed(0)}%</span>
                          <span>Quality: {(src.scores.quality_score * 100).toFixed(0)}%</span>
                          <span>Text chars: {src.extracted_text_length}</span>
                        </div>

                        <div className="flex items-center gap-2">
                          <Button
                            size="sm"
                            variant={active ? "primary" : "outline"}
                            onClick={() => setSelectedSourceId(src.source_id)}
                          >
                            Inspect Content
                          </Button>
                          {safeUrl ? (
                            <a
                              href={safeUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="inline-flex items-center gap-1 rounded-md border border-[var(--border-strong)] px-2.5 py-1 text-xs text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                            >
                              <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                              Open
                            </a>
                          ) : null}
                        </div>
                      </div>
                    </div>
                  );
                })}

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
              </div>

              {/* Detail Panel */}
              {selectedSourceId ? (
                <aside aria-label="Source detail" className="lg:col-span-5">
                  <Card className="sticky top-20">
                    <CardHeader>
                      <div>
                        <CardTitle className="text-sm">Extracted Source Detail</CardTitle>
                        <CardDescription>Sanitized full-text content & evidence</CardDescription>
                      </div>
                      <button
                        type="button"
                        onClick={() => setSelectedSourceId(null)}
                        aria-label="Close source detail"
                        className="rounded p-1 text-[var(--text-muted)] hover:bg-[var(--bg-elevated)]"
                      >
                        <X className="h-4 w-4" aria-hidden="true" />
                      </button>
                    </CardHeader>
                    <CardContent className="space-y-4">
                      {detailQuery.isLoading ? (
                        <LoadingSkeleton rows={3} />
                      ) : detailQuery.isError ? (
                        <ErrorAlert error={detailQuery.error} />
                      ) : detailQuery.data ? (
                        <>
                          <div className="space-y-1">
                            <h3 className="text-sm font-semibold text-[var(--text-primary)]">
                              {detailQuery.data.source.extracted_title ??
                                detailQuery.data.source.title}
                            </h3>
                            <p className="break-all font-mono text-[11px] text-[var(--text-muted)]">
                              {detailQuery.data.source.canonical_url}
                            </p>
                            {detailQuery.data.source.author ? (
                              <p className="text-xs text-[var(--text-secondary)]">
                                Author: {detailQuery.data.source.author}
                              </p>
                            ) : null}
                          </div>

                          <div>
                            <p className="mb-1 text-xs font-semibold text-[var(--text-primary)]">
                              Extracted Content
                            </p>
                            <div className="max-h-64 overflow-y-auto rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-app)] p-3 text-xs leading-6 whitespace-pre-wrap text-[var(--text-secondary)]">
                              {detailQuery.data.source.extracted_text ||
                                "No extracted article body stored for this source."}
                            </div>
                          </div>

                          <div>
                            <p className="mb-1 text-xs font-semibold text-[var(--text-primary)]">
                              Associated Evidence ({linkedEvidenceQuery.data?.evidence.length ?? 0})
                            </p>
                            {linkedEvidenceQuery.data && linkedEvidenceQuery.data.evidence.length > 0 ? (
                              <ul className="space-y-2">
                                {linkedEvidenceQuery.data.evidence.map((ev) => (
                                  <li
                                    key={ev.evidence_id}
                                    className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-2.5 text-xs"
                                  >
                                    <StatusBadge status={ev.verification_status} />
                                    <p className="mt-1 italic text-[var(--text-primary)]">
                                      "{ev.exact_quote}"
                                    </p>
                                  </li>
                                ))}
                              </ul>
                            ) : (
                              <p className="text-xs text-[var(--text-muted)]">
                                No evidence passages linked to this source.
                              </p>
                            )}
                          </div>
                        </>
                      ) : null}
                    </CardContent>
                  </Card>
                </aside>
              ) : null}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
