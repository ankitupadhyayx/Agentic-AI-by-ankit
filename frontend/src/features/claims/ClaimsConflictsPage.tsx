import { useMemo, useState } from "react";
import { useParams } from "react-router-dom";
import { AlertTriangle, CheckCircle2, Scale } from "lucide-react";
import { ExecutionSubNav } from "@/components/layout/ExecutionSubNav";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/Card";
import { EmptyState, ErrorAlert, LoadingSkeleton } from "@/components/ui/StateViews";
import { StatusBadge } from "@/components/ui/StatusBadge";
import {
  useExecutionClaimsQuery,
  useExecutionConflictsQuery,
  useExecutionEvidenceQuery,
} from "@/hooks/useResearchQueries";
import type { EvidenceSummaryItem } from "@/types/api";

export function ClaimsConflictsPage() {
  const { executionId = "" } = useParams<{ executionId: string }>();
  const [supportFilter, setSupportFilter] = useState("");
  const [importanceFilter, setImportanceFilter] = useState("");
  const [severityFilter, setSeverityFilter] = useState("");
  const [resolutionFilter, setResolutionFilter] = useState("");

  const claimsQuery = useExecutionClaimsQuery(executionId, {
    support_status: supportFilter || undefined,
    importance: importanceFilter || undefined,
    limit: 50,
    offset: 0,
  });
  const conflictsQuery = useExecutionConflictsQuery(executionId, {
    severity: severityFilter || undefined,
    resolution_status: resolutionFilter || undefined,
    limit: 50,
    offset: 0,
  });
  const evidenceQuery = useExecutionEvidenceQuery(executionId, { limit: 100, offset: 0 });

  const evidenceById = useMemo(() => {
    const map = new Map<string, EvidenceSummaryItem>();
    for (const item of evidenceQuery.data?.evidence ?? []) {
      map.set(item.evidence_id, item);
    }
    return map;
  }, [evidenceQuery.data]);

  return (
    <div className="space-y-6">
      <ExecutionSubNav executionId={executionId} />

      {/* Side-by-Side Conflicts Section */}
      <Card>
        <CardHeader>
          <div className="flex items-start gap-2.5">
            <AlertTriangle className="mt-0.5 h-5 w-5 text-[var(--status-warn-fg)]" aria-hidden="true" />
            <div>
              <CardTitle>Cross-Source Conflicts & Disagreements</CardTitle>
              <CardDescription>
                Side-by-side comparison of competing evidence passages without hiding unresolved contradictions
              </CardDescription>
            </div>
          </div>
          <div className="flex flex-wrap gap-2">
            <select
              aria-label="Filter conflicts by severity"
              value={severityFilter}
              onChange={(e) => setSeverityFilter(e.target.value)}
              className="h-9 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-app)] px-2.5 text-xs text-[var(--text-primary)]"
            >
              <option value="">All severities</option>
              <option value="HIGH">High</option>
              <option value="MEDIUM">Medium</option>
              <option value="LOW">Low</option>
            </select>
            <select
              aria-label="Filter conflicts by resolution status"
              value={resolutionFilter}
              onChange={(e) => setResolutionFilter(e.target.value)}
              className="h-9 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-app)] px-2.5 text-xs text-[var(--text-primary)]"
            >
              <option value="">All resolutions</option>
              <option value="UNRESOLVED">Unresolved</option>
              <option value="CONTEXTUALLY_EXPLAINED">Contextually Explained</option>
              <option value="POTENTIAL_CONFLICT">Potential Conflict</option>
            </select>
          </div>
        </CardHeader>
        <CardContent>
          {conflictsQuery.isLoading ? (
            <LoadingSkeleton rows={2} />
          ) : conflictsQuery.isError ? (
            <ErrorAlert error={conflictsQuery.error} onRetry={() => void conflictsQuery.refetch()} />
          ) : !conflictsQuery.data || conflictsQuery.data.conflicts.length === 0 ? (
            <EmptyState
              title="No Cross-Source Conflicts Detected"
              description="Either sources agree across collected evidence or no conflicting statements matched the filter."
              icon={<CheckCircle2 className="h-6 w-6" aria-hidden="true" />}
            />
          ) : (
            <div className="space-y-4">
              {conflictsQuery.data.conflicts.map((conflict) => (
                <div
                  key={conflict.conflict_id}
                  className="rounded-xl border border-[var(--status-warn-border)] bg-[var(--bg-app)] p-4"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <StatusBadge status={conflict.severity} />
                    <StatusBadge status={conflict.resolution_status} />
                    <span className="rounded bg-[var(--bg-elevated)] px-2 py-0.5 font-mono text-xs text-[var(--text-secondary)]">
                      {conflict.conflict_category}
                    </span>
                  </div>
                  <p className="mt-2 text-sm font-medium text-[var(--text-primary)]">
                    {conflict.description}
                  </p>
                  {conflict.resolution_notes ? (
                    <p className="mt-1 text-xs text-[var(--text-secondary)]">
                      Analysis Note: {conflict.resolution_notes}
                    </p>
                  ) : null}

                  <div className="mt-4 grid gap-4 md:grid-cols-2">
                    <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3">
                      <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                        Position A Evidence
                      </p>
                      <ul className="space-y-2">
                        {conflict.side_a_evidence_ids.map((eid) => {
                          const ev = evidenceById.get(eid);
                          return (
                            <li key={eid} className="text-xs">
                              {ev ? (
                                <>
                                  <blockquote className="italic text-[var(--text-primary)]">
                                    "{ev.exact_quote}"
                                  </blockquote>
                                  <p className="mt-0.5 text-[11px] text-[var(--text-muted)]">
                                    {ev.source_title} ({ev.domain})
                                  </p>
                                </>
                              ) : (
                                <span className="font-mono text-[11px] text-[var(--text-muted)]">
                                  Evidence {eid}
                                </span>
                              )}
                            </li>
                          );
                        })}
                      </ul>
                    </div>

                    <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3">
                      <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                        Position B Evidence
                      </p>
                      <ul className="space-y-2">
                        {conflict.side_b_evidence_ids.map((eid) => {
                          const ev = evidenceById.get(eid);
                          return (
                            <li key={eid} className="text-xs">
                              {ev ? (
                                <>
                                  <blockquote className="italic text-[var(--text-primary)]">
                                    "{ev.exact_quote}"
                                  </blockquote>
                                  <p className="mt-0.5 text-[11px] text-[var(--text-muted)]">
                                    {ev.source_title} ({ev.domain})
                                  </p>
                                </>
                              ) : (
                                <span className="font-mono text-[11px] text-[var(--text-muted)]">
                                  Evidence {eid}
                                </span>
                              )}
                            </li>
                          );
                        })}
                      </ul>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Extracted Claims Section */}
      <Card>
        <CardHeader>
          <div className="flex items-start gap-2.5">
            <Scale className="mt-0.5 h-5 w-5 text-[var(--accent-text)]" aria-hidden="true" />
            <div>
              <CardTitle>Claims & Evidence Support Mapping</CardTitle>
              <CardDescription>
                Structured claims evaluated against supporting, partial, or contradicting passages
              </CardDescription>
            </div>
          </div>
          <div className="flex flex-wrap gap-2">
            <select
              aria-label="Filter claims by support status"
              value={supportFilter}
              onChange={(e) => setSupportFilter(e.target.value)}
              className="h-9 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-app)] px-2.5 text-xs text-[var(--text-primary)]"
            >
              <option value="">All support statuses</option>
              <option value="SUPPORTED">Supported</option>
              <option value="PARTIALLY_SUPPORTED">Partially Supported</option>
              <option value="CONTRADICTED">Contradicted</option>
              <option value="UNSUPPORTED">Unsupported</option>
              <option value="INSUFFICIENT_EVIDENCE">Insufficient Evidence</option>
            </select>
            <select
              aria-label="Filter claims by importance"
              value={importanceFilter}
              onChange={(e) => setImportanceFilter(e.target.value)}
              className="h-9 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-app)] px-2.5 text-xs text-[var(--text-primary)]"
            >
              <option value="">All importance levels</option>
              <option value="HIGH">High</option>
              <option value="MEDIUM">Medium</option>
              <option value="LOW">Low</option>
            </select>
          </div>
        </CardHeader>
        <CardContent>
          {claimsQuery.isLoading ? (
            <LoadingSkeleton rows={4} />
          ) : claimsQuery.isError ? (
            <ErrorAlert error={claimsQuery.error} onRetry={() => void claimsQuery.refetch()} />
          ) : !claimsQuery.data || claimsQuery.data.claims.length === 0 ? (
            <EmptyState title="No Claims Extracted" description="No claims matched the active filters." />
          ) : (
            <div className="space-y-4">
              {claimsQuery.data.claims.map((claim) => (
                <div
                  key={claim.claim_id}
                  className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-app)] p-4"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <StatusBadge status={claim.support_status} />
                      <StatusBadge status={claim.importance} />
                      <span className="rounded bg-[var(--bg-elevated)] px-2 py-0.5 font-mono text-[11px] text-[var(--text-secondary)]">
                        {claim.claim_category}
                      </span>
                    </div>
                    <span className="tabular-nums text-xs font-medium text-[var(--text-secondary)]">
                      Confidence: {(claim.confidence_score * 100).toFixed(0)}% ({claim.confidence_label})
                    </span>
                  </div>

                  <p className="mt-2.5 text-sm font-medium text-[var(--text-primary)]">
                    {claim.claim_text}
                  </p>
                  {claim.limitations ? (
                    <p className="mt-1 text-xs text-[var(--status-warn-fg)]">
                      Limitation: {claim.limitations}
                    </p>
                  ) : null}

                  {claim.evidence_links.length > 0 ? (
                    <ul className="mt-3 space-y-2 border-t border-[var(--border-subtle)] pt-3">
                      {claim.evidence_links.map((link) => {
                        const ev = evidenceById.get(link.evidence_id);
                        return (
                          <li
                            key={link.link_id}
                            className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-2.5 text-xs"
                          >
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <span className="font-mono text-[11px] font-semibold text-[var(--accent-text)]">
                                {link.stance}
                              </span>
                              <span className="tabular-nums text-[11px] text-[var(--text-muted)]">
                                Relevance {(link.relevance_score * 100).toFixed(0)}%
                              </span>
                            </div>
                            <p className="mt-1 text-[var(--text-secondary)]">
                              {link.rationale_summary}
                            </p>
                            {ev ? (
                              <p className="mt-1 italic text-[var(--text-muted)]">
                                "{ev.exact_quote}" — {ev.domain}
                              </p>
                            ) : null}
                          </li>
                        );
                      })}
                    </ul>
                  ) : null}
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
