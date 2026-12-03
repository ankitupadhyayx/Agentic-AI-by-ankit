import { useState } from "react";
import { useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { ExternalLink, FileSearch, X } from "lucide-react";
import { ExecutionSubNav } from "@/components/layout/ExecutionSubNav";
import { Button } from "@/components/ui/Button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/Card";
import { EmptyState, ErrorAlert, LoadingSkeleton } from "@/components/ui/StateViews";
import { StatusBadge } from "@/components/ui/StatusBadge";
import {
  queryKeys,
  useExecutionClaimsQuery,
  useExecutionEvidenceQuery,
  useExecutionSourcesQuery,
} from "@/hooks/useResearchQueries";
import { useAuth } from "@/lib/auth";
import { formatDateTime, sanitizeExternalUrl } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { researchApi } from "@/services/researchApi";

export function EvidenceExplorerPage() {
  const { executionId = "" } = useParams<{ executionId: string }>();
  const { locale } = useI18n();
  const { getAuthHeaders } = useAuth();

  const [verificationFilter, setVerificationFilter] = useState("");
  const [sourceFilter, setSourceFilter] = useState("");
  const [claimFilter, setClaimFilter] = useState("");
  const [typeFilter, setTypeFilter] = useState("");
  const [offset, setOffset] = useState(0);
  const [selectedEvidenceId, setSelectedEvidenceId] = useState<string | null>(null);
  const limit = 20;

  const sourcesQuery = useExecutionSourcesQuery(executionId, { limit: 100, offset: 0 });
  const claimsQuery = useExecutionClaimsQuery(executionId, { limit: 100, offset: 0 });
  const evidenceQuery = useExecutionEvidenceQuery(executionId, {
    verification_status: verificationFilter || undefined,
    source_id: sourceFilter || undefined,
    evidence_type: typeFilter || undefined,
    limit,
    offset,
  });

  const detailQuery = useQuery({
    queryKey: queryKeys.evidenceDetail(executionId, selectedEvidenceId ?? "", "detail"),
    queryFn: ({ signal }) =>
      researchApi.getEvidenceDetail(executionId, selectedEvidenceId!, getAuthHeaders(), signal),
    enabled: Boolean(executionId && selectedEvidenceId),
  });

  const items = evidenceQuery.data?.evidence ?? [];
  const filteredItems = claimFilter
    ? items.filter((item) => item.claim_ids.includes(claimFilter))
    : items;
  const pagination = evidenceQuery.data?.pagination;

  return (
    <div className="space-y-6">
      <ExecutionSubNav executionId={executionId} />

      <Card>
        <CardHeader>
          <div>
            <CardTitle>Evidence Explorer</CardTitle>
            <CardDescription>
              Source-anchored quotes verified with character-offset provenance
            </CardDescription>
          </div>
        </CardHeader>

        <CardContent className="space-y-5">
          {/* Filters */}
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <select
              aria-label="Filter by verification status"
              value={verificationFilter}
              onChange={(e) => {
                setVerificationFilter(e.target.value);
                setOffset(0);
              }}
              className="h-9 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-app)] px-3 text-sm text-[var(--text-primary)]"
            >
              <option value="">All verification statuses</option>
              <option value="VERIFIED">Verified</option>
              <option value="UNVERIFIED">Unverified</option>
              <option value="QUOTE_MISMATCH">Quote Mismatch</option>
              <option value="SOURCE_UNAVAILABLE">Source Unavailable</option>
            </select>

            <select
              aria-label="Filter by source"
              value={sourceFilter}
              onChange={(e) => {
                setSourceFilter(e.target.value);
                setOffset(0);
              }}
              className="h-9 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-app)] px-3 text-sm text-[var(--text-primary)]"
            >
              <option value="">All sources</option>
              {(sourcesQuery.data?.sources ?? []).map((src) => (
                <option key={src.source_id} value={src.source_id}>
                  {src.domain} — {src.title.slice(0, 45)}
                </option>
              ))}
            </select>

            <select
              aria-label="Filter by claim"
              value={claimFilter}
              onChange={(e) => setClaimFilter(e.target.value)}
              className="h-9 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-app)] px-3 text-sm text-[var(--text-primary)]"
            >
              <option value="">All claims</option>
              {(claimsQuery.data?.claims ?? []).map((cl) => (
                <option key={cl.claim_id} value={cl.claim_id}>
                  {cl.claim_text.slice(0, 60)}
                </option>
              ))}
            </select>

            <select
              aria-label="Filter by evidence type"
              value={typeFilter}
              onChange={(e) => {
                setTypeFilter(e.target.value);
                setOffset(0);
              }}
              className="h-9 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-app)] px-3 text-sm text-[var(--text-primary)]"
            >
              <option value="">All evidence types</option>
              <option value="DIRECT_QUOTE">Direct Quote</option>
              <option value="STATISTICAL">Statistical</option>
              <option value="TECHNICAL_FACT">Technical Fact</option>
              <option value="METHODOLOGY">Methodology</option>
              <option value="DATE_EVENT">Date / Event</option>
              <option value="OPINION_ATTRIBUTED">Attributed Opinion</option>
            </select>
          </div>

          {evidenceQuery.isLoading ? (
            <LoadingSkeleton rows={4} />
          ) : evidenceQuery.isError ? (
            <ErrorAlert error={evidenceQuery.error} onRetry={() => void evidenceQuery.refetch()} />
          ) : filteredItems.length === 0 ? (
            <EmptyState
              title="No Evidence Passages Found"
              description="Adjust filters or wait for evidence collection to complete."
              icon={<FileSearch className="h-6 w-6" aria-hidden="true" />}
            />
          ) : (
            <div className="grid gap-6 lg:grid-cols-12">
              <div className={selectedEvidenceId ? "space-y-3 lg:col-span-7" : "space-y-3 lg:col-span-12"}>
                {filteredItems.map((ev) => {
                  const safeUrl = sanitizeExternalUrl(ev.source_url);
                  const active = selectedEvidenceId === ev.evidence_id;
                  return (
                    <div
                      key={ev.evidence_id}
                      className={`rounded-xl border p-4 ${
                        active
                          ? "border-[var(--accent)] bg-[var(--accent-soft)]/35"
                          : "border-[var(--border-subtle)] bg-[var(--bg-app)]"
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <StatusBadge status={ev.verification_status} />
                          <span className="rounded bg-[var(--bg-elevated)] px-2 py-0.5 font-mono text-[11px] text-[var(--text-secondary)]">
                            {ev.evidence_type}
                          </span>
                          <span className="text-xs text-[var(--text-muted)]">{ev.domain}</span>
                        </div>
                        <span className="tabular-nums text-xs text-[var(--text-muted)]">
                          Quality {(ev.quality_score * 100).toFixed(0)}% · Relevance{" "}
                          {(ev.relevance_score * 100).toFixed(0)}%
                        </span>
                      </div>

                      <blockquote className="mt-2.5 border-l-3 border-[var(--accent)] pl-3 text-sm italic text-[var(--text-primary)]">
                        "{ev.exact_quote}"
                      </blockquote>

                      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-xs text-[var(--text-muted)]">
                        <span>
                          Source: <strong className="text-[var(--text-secondary)]">{ev.source_title}</strong> ·{" "}
                          {ev.claim_ids.length} linked claim(s)
                        </span>
                        <div className="flex items-center gap-2">
                          <Button
                            size="sm"
                            variant={active ? "primary" : "outline"}
                            onClick={() => setSelectedEvidenceId(ev.evidence_id)}
                          >
                            Inspect Provenance
                          </Button>
                          {safeUrl ? (
                            <a
                              href={safeUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="inline-flex items-center gap-1 text-xs text-[var(--accent-text)] hover:underline"
                            >
                              <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                              Source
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

              {selectedEvidenceId ? (
                <aside aria-label="Evidence provenance detail" className="lg:col-span-5">
                  <Card className="sticky top-20">
                    <CardHeader>
                      <div>
                        <CardTitle className="text-sm">Evidence Provenance</CardTitle>
                        <CardDescription>Character offsets & hash verification</CardDescription>
                      </div>
                      <button
                        type="button"
                        onClick={() => setSelectedEvidenceId(null)}
                        aria-label="Close evidence provenance"
                        className="rounded p-1 text-[var(--text-muted)] hover:bg-[var(--bg-elevated)]"
                      >
                        <X className="h-4 w-4" aria-hidden="true" />
                      </button>
                    </CardHeader>
                    <CardContent className="space-y-3 text-xs">
                      {detailQuery.isLoading ? (
                        <LoadingSkeleton rows={3} />
                      ) : detailQuery.isError ? (
                        <ErrorAlert error={detailQuery.error} />
                      ) : detailQuery.data ? (
                        <>
                          <div className="flex items-center justify-between">
                            <StatusBadge status={detailQuery.data.evidence.verification_status} />
                            <span className="tabular-nums text-[var(--text-muted)]">
                              Retrieved {formatDateTime(detailQuery.data.evidence.retrieved_at, locale)}
                            </span>
                          </div>
                          <div>
                            <p className="font-semibold text-[var(--text-primary)]">
                              Surrounding Context
                            </p>
                            <p className="mt-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-app)] p-3 leading-6 text-[var(--text-secondary)]">
                              {detailQuery.data.evidence.supporting_text}
                            </p>
                          </div>
                          <div className="space-y-1 font-mono text-[11px] text-[var(--text-muted)]">
                            <p>
                              Offsets:{" "}
                              {detailQuery.data.evidence.char_start ?? "—"} ..{" "}
                              {detailQuery.data.evidence.char_end ?? "—"}
                            </p>
                            <p className="break-all">
                              Quote SHA-256: {detailQuery.data.evidence.quote_hash}
                            </p>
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
