import { useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  Activity,
  AlertCircle,
  Ban,
  CheckCircle2,
  Clock,
  FileText,
  Layers,
  RefreshCw,
  Wifi,
  WifiOff,
} from "lucide-react";
import { ExecutionSubNav } from "@/components/layout/ExecutionSubNav";
import { Button } from "@/components/ui/Button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/Card";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { EmptyState, ErrorAlert, LoadingSkeleton } from "@/components/ui/StateViews";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { useToast } from "@/components/ui/ToastProvider";
import {
  useCancelExecutionMutation,
  useExecutionEventsQuery,
  useExecutionEvidenceQuery,
  useExecutionPlanQuery,
  useExecutionReportQuery,
  useExecutionSourcesQuery,
  useExecutionStatusQuery,
  useGenerateReportMutation,
} from "@/hooks/useResearchQueries";
import { formatDateTime, formatDurationSeconds } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { isTerminalExecutionStatus } from "@/lib/status";
import { ApiError } from "@/services/apiClient";

export function ResearchWorkspacePage() {
  const { executionId = "" } = useParams<{ executionId: string }>();
  const { t, locale } = useI18n();
  const { pushToast } = useToast();
  const [confirmCancelOpen, setConfirmCancelOpen] = useState(false);

  const statusQuery = useExecutionStatusQuery(executionId);
  const exec = statusQuery.data;
  const terminal = isTerminalExecutionStatus(exec?.status);
  const shouldPoll = Boolean(exec) && !terminal;

  const planQuery = useExecutionPlanQuery(executionId, shouldPoll);
  const eventsQuery = useExecutionEventsQuery(executionId, shouldPoll);
  const sourcesQuery = useExecutionSourcesQuery(
    executionId,
    { limit: 6, offset: 0, sort_by: "final_score", sort_order: "desc" },
    shouldPoll,
  );
  const evidenceQuery = useExecutionEvidenceQuery(executionId, { limit: 5, offset: 0 }, shouldPoll);
  const reportQuery = useExecutionReportQuery(executionId, terminal);

  const cancelMutation = useCancelExecutionMutation(executionId);
  const generateReportMutation = useGenerateReportMutation(executionId);

  // Deduplicate persisted events safely by sequence_number across polls
  const deduplicatedEvents = useMemo(() => {
    const raw = eventsQuery.data?.events ?? [];
    const bySeq = new Map<number, (typeof raw)[number]>();
    for (const evt of raw) {
      bySeq.set(evt.sequence_number, evt);
    }
    return Array.from(bySeq.values()).sort((a, b) => b.sequence_number - a.sequence_number);
  }, [eventsQuery.data]);

  const handleManualRefresh = () => {
    void statusQuery.refetch();
    void planQuery.refetch();
    void eventsQuery.refetch();
    void sourcesQuery.refetch();
    void evidenceQuery.refetch();
  };

  if (statusQuery.isLoading) {
    return (
      <div className="space-y-4">
        <ExecutionSubNav executionId={executionId} />
        <LoadingSkeleton rows={5} />
      </div>
    );
  }

  if (statusQuery.isError) {
    return (
      <div className="space-y-4">
        <ExecutionSubNav executionId={executionId} />
        <ErrorAlert
          error={statusQuery.error}
          title="Unable to Load Execution Workspace"
          onRetry={() => void statusQuery.refetch()}
        />
      </div>
    );
  }

  if (!exec) {
    return null;
  }

  const isDisconnected = statusQuery.isRefetchError || (statusQuery.failureCount > 0 && shouldPoll);
  const reportExists = Boolean(reportQuery.data?.report_id);

  return (
    <div className="space-y-6">
      <ExecutionSubNav executionId={executionId} />

      {/* Execution Summary Header */}
      <Card>
        <CardContent className="p-6">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="min-w-0 flex-1 space-y-2">
              <div className="flex flex-wrap items-center gap-2.5">
                <StatusBadge status={exec.status} />
                {exec.current_stage ? (
                  <span className="inline-flex items-center gap-1 rounded-md bg-[var(--bg-elevated)] px-2 py-0.5 font-mono text-xs text-[var(--text-secondary)]">
                    <Layers className="h-3 w-3" aria-hidden="true" />
                    {exec.current_stage}
                  </span>
                ) : null}
                {(exec.recovery_attempts ?? 0) > 0 ? (
                  <span className="rounded-md bg-[var(--status-warn-bg)] px-2 py-0.5 text-xs font-medium text-[var(--status-warn-fg)]">
                    Recovered ({exec.recovery_attempts}x)
                  </span>
                ) : null}
                <span
                  aria-live="polite"
                  className="inline-flex items-center gap-1.5 text-xs text-[var(--text-muted)]"
                >
                  {isDisconnected ? (
                    <>
                      <WifiOff className="h-3.5 w-3.5 text-[var(--status-warn-fg)]" aria-hidden="true" />
                      <span>{t("pollingReconnecting")}</span>
                    </>
                  ) : shouldPoll ? (
                    <>
                      <Wifi className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" aria-hidden="true" />
                      <span>{t("pollingActive")}</span>
                    </>
                  ) : (
                    <>
                      <CheckCircle2 className="h-3.5 w-3.5 text-[var(--text-muted)]" aria-hidden="true" />
                      <span>{t("pollingPaused")}</span>
                    </>
                  )}
                </span>
              </div>

              <h1 className="text-xl font-bold text-[var(--text-primary)]">{exec.objective}</h1>

              <div className="flex flex-wrap items-center gap-4 text-xs text-[var(--text-muted)] tabular-nums">
                <span>Execution: {exec.execution_id}</span>
                <span>Started: {formatDateTime(exec.started_at, locale)}</span>
                <span>Duration: {formatDurationSeconds(exec.duration_seconds)}</span>
                <span>Sources: {sourcesQuery.data?.pagination.total ?? 0}</span>
                <span>Evidence: {evidenceQuery.data?.pagination.total ?? 0}</span>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <Button variant="outline" size="sm" onClick={handleManualRefresh}>
                <RefreshCw
                  className={`h-3.5 w-3.5 ${statusQuery.isFetching ? "animate-spin" : ""}`}
                  aria-hidden="true"
                />
                {t("refreshNow")}
              </Button>

              {!terminal ? (
                <Button
                  variant="danger"
                  size="sm"
                  onClick={() => setConfirmCancelOpen(true)}
                  disabled={exec.cancellation_requested || cancelMutation.isPending}
                >
                  <Ban className="h-3.5 w-3.5" aria-hidden="true" />
                  {exec.cancellation_requested ? "Cancelling..." : t("cancelExecution")}
                </Button>
              ) : (
                <>
                  <Link to={`/research/${executionId}/results`}>
                    <Button variant="secondary" size="sm">
                      {t("viewResults")}
                    </Button>
                  </Link>
                  {reportExists ? (
                    <Link to={`/research/${executionId}/report`}>
                      <Button size="sm">
                        <FileText className="h-3.5 w-3.5" aria-hidden="true" />
                        {t("viewReport")}
                      </Button>
                    </Link>
                  ) : (
                    <Button
                      size="sm"
                      loading={generateReportMutation.isPending}
                      onClick={() => {
                        const idemKey =
                          typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
                            ? `ui-rep-${crypto.randomUUID()}`
                            : undefined;
                        generateReportMutation.mutate(
                          { regenerate: false, idempotencyKey: idemKey },
                          {
                            onSuccess: () => pushToast("Research report ready.", "success"),
                            onError: (err) =>
                              pushToast(
                                err instanceof Error ? err.message : "Failed generating report.",
                                "error",
                              ),
                          },
                        );
                      }}
                    >
                      <FileText className="h-3.5 w-3.5" aria-hidden="true" />
                      {t("generateReport")}
                    </Button>
                  )}
                </>
              )}
            </div>
          </div>

          {/* Progress Bar */}
          <div className="mt-5 space-y-2">
            <div className="flex items-center justify-between text-xs">
              <span className="font-medium text-[var(--text-secondary)]">
                Task Progress ({exec.progress_summary.completed_tasks} /{" "}
                {exec.progress_summary.total_tasks} completed)
              </span>
              <span className="tabular-nums font-semibold text-[var(--text-primary)]">
                {exec.progress_summary.completion_percentage.toFixed(0)}%
              </span>
            </div>
            <div
              role="progressbar"
              aria-valuenow={Math.round(exec.progress_summary.completion_percentage)}
              aria-valuemin={0}
              aria-valuemax={100}
              className="h-2.5 w-full overflow-hidden rounded-full bg-[var(--bg-elevated)]"
            >
              <div
                className="h-full rounded-full bg-[var(--accent)] transition-[width] duration-300"
                style={{ width: `${Math.min(100, exec.progress_summary.completion_percentage)}%` }}
              />
            </div>
            {exec.error_summary ? (
              <div
                role="alert"
                className="mt-3 flex items-start gap-2 rounded-lg border border-[var(--status-warn-border)] bg-[var(--status-warn-bg)] px-3 py-2 text-xs text-[var(--status-warn-fg)]"
              >
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                <div>
                  <span className="font-mono font-semibold">{exec.error_code}: </span>
                  <span>{exec.error_summary}</span>
                </div>
              </div>
            ) : null}
          </div>
        </CardContent>
      </Card>

      <div className="grid gap-6 lg:grid-cols-12">
        {/* Research Plan & Task DAG */}
        <Card className="lg:col-span-7">
          <CardHeader>
            <div>
              <CardTitle>Structured Research Plan</CardTitle>
              <CardDescription>
                {planQuery.data
                  ? `${planQuery.data.tasks.length} planned tasks · ${planQuery.data.validation_status}`
                  : "Waiting for Gemini research planner..."}
              </CardDescription>
            </div>
          </CardHeader>
          <CardContent>
            {planQuery.isLoading ? (
              <LoadingSkeleton rows={3} />
            ) : planQuery.isError &&
              planQuery.error instanceof ApiError &&
              planQuery.error.status === 404 ? (
              <EmptyState
                title="Plan Not Generated Yet"
                description="The planner creates and validates the execution graph once the PLANNING stage completes."
                icon={<Clock className="h-6 w-6" aria-hidden="true" />}
              />
            ) : planQuery.isError ? (
              <ErrorAlert error={planQuery.error} onRetry={() => void planQuery.refetch()} />
            ) : planQuery.data ? (
              <div className="space-y-3">
                {planQuery.data.summary ? (
                  <p className="rounded-lg bg-[var(--bg-elevated)] px-3 py-2 text-sm text-[var(--text-secondary)]">
                    {planQuery.data.summary}
                  </p>
                ) : null}
                <ul className="space-y-2.5">
                  {planQuery.data.tasks.map((task) => (
                    <li
                      key={task.task_id}
                      className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-app)] p-3.5"
                    >
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div>
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-mono text-xs font-semibold text-[var(--accent-text)]">
                              {task.task_id}
                            </span>
                            <span className="text-sm font-semibold text-[var(--text-primary)]">
                              {task.title}
                            </span>
                          </div>
                          <p className="mt-1 text-xs text-[var(--text-secondary)]">
                            {task.description}
                          </p>
                        </div>
                        <StatusBadge status={task.status} />
                      </div>
                      <div className="mt-2.5 flex flex-wrap items-center gap-3 text-[11px] text-[var(--text-muted)]">
                        <span>Tool: {task.assigned_tool ?? "analytical"}</span>
                        <span>Attempts: {task.attempt_count}</span>
                        {task.dependencies.length > 0 ? (
                          <span>Depends on: {task.dependencies.join(", ")}</span>
                        ) : null}
                      </div>
                      {task.error_summary ? (
                        <p className="mt-2 rounded bg-[var(--status-error-bg)] px-2.5 py-1 text-xs text-[var(--status-error-fg)]">
                          {task.error_code ? `${task.error_code}: ` : ""}
                          {task.error_summary}
                        </p>
                      ) : null}
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
          </CardContent>
        </Card>

        {/* Persisted Agent Activity Timeline */}
        <Card className="lg:col-span-5">
          <CardHeader>
            <div>
              <CardTitle>Agent Activity Timeline</CardTitle>
              <CardDescription>
                {deduplicatedEvents.length} recorded execution events
              </CardDescription>
            </div>
          </CardHeader>
          <CardContent className="max-h-[580px] overflow-y-auto">
            {eventsQuery.isLoading ? (
              <LoadingSkeleton rows={4} />
            ) : eventsQuery.isError ? (
              <ErrorAlert error={eventsQuery.error} onRetry={() => void eventsQuery.refetch()} />
            ) : deduplicatedEvents.length === 0 ? (
              <EmptyState
                title="No Events Yet"
                description="Audit events will appear as the orchestrator progresses."
                icon={<Activity className="h-6 w-6" aria-hidden="true" />}
              />
            ) : (
              <ol className="relative space-y-3 border-l border-[var(--border-subtle)] pl-4">
                {deduplicatedEvents.map((evt) => (
                  <li key={evt.event_id} className="relative">
                    <span
                      className="absolute -left-[21px] top-1.5 h-2.5 w-2.5 rounded-full border border-[var(--bg-surface)] bg-[var(--accent)]"
                      aria-hidden="true"
                    />
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-mono text-xs font-semibold text-[var(--text-primary)]">
                        #{evt.sequence_number} {evt.event_type}
                      </span>
                      <StatusBadge status={evt.status} />
                    </div>
                    <div className="mt-0.5 flex flex-wrap items-center gap-2 text-[11px] text-[var(--text-muted)] tabular-nums">
                      <span>{formatDateTime(evt.timestamp, locale)}</span>
                      {evt.tool_name ? <span>Tool: {evt.tool_name}</span> : null}
                      {evt.task_id ? <span>Task: {evt.task_id}</span> : null}
                      {evt.duration_ms !== null ? <span>{evt.duration_ms.toFixed(0)} ms</span> : null}
                    </div>
                    {evt.output_summary ? (
                      <p className="mt-1 text-xs text-[var(--text-secondary)]">
                        {evt.output_summary}
                      </p>
                    ) : null}
                    {evt.error_code ? (
                      <p className="mt-1 font-mono text-[11px] text-[var(--status-error-fg)]">
                        Error: {evt.error_code}
                      </p>
                    ) : null}
                  </li>
                ))}
              </ol>
            )}
          </CardContent>
        </Card>
      </div>

      {/* Discovered Sources Preview */}
      {sourcesQuery.data && sourcesQuery.data.sources.length > 0 ? (
        <Card>
          <CardHeader>
            <div>
              <CardTitle>Top Discovered Sources</CardTitle>
              <CardDescription>
                Showing top {sourcesQuery.data.sources.length} of{" "}
                {sourcesQuery.data.pagination.total} ranked sources
              </CardDescription>
            </div>
            <Link
              to={`/research/${executionId}/sources`}
              className="text-xs font-medium text-[var(--accent-text)] hover:underline"
            >
              Open Source Explorer
            </Link>
          </CardHeader>
          <CardContent className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
            {sourcesQuery.data.sources.map((src) => (
              <div
                key={src.source_id}
                className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-app)] p-3.5"
              >
                <div className="flex items-start justify-between gap-2">
                  <span className="font-mono text-[11px] text-[var(--text-muted)]">{src.domain}</span>
                  <StatusBadge status={src.extraction_status} />
                </div>
                <p className="mt-1 line-clamp-2 text-sm font-medium text-[var(--text-primary)]">
                  {src.title}
                </p>
                <p className="mt-1 text-xs text-[var(--text-muted)] tabular-nums">
                  Score: {(src.scores.final_score * 100).toFixed(0)}%
                </p>
              </div>
            ))}
          </CardContent>
        </Card>
      ) : null}

      <ConfirmDialog
        open={confirmCancelOpen}
        title={t("confirmCancelTitle")}
        description={t("confirmCancelBody")}
        confirmLabel={t("confirmAction")}
        cancelLabel={t("keepRunning")}
        loading={cancelMutation.isPending}
        onClose={() => setConfirmCancelOpen(false)}
        onConfirm={() => {
          cancelMutation.mutate("Cancelled by user from Workspace UI.", {
            onSuccess: (res) => {
              setConfirmCancelOpen(false);
              pushToast(res.message, "info");
            },
            onError: (err) => {
              setConfirmCancelOpen(false);
              pushToast(
                err instanceof Error ? err.message : "Cancellation request failed.",
                "error",
              );
            },
          });
        }}
      />
    </div>
  );
}
