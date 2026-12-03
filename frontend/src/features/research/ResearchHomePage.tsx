import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import {
  ArrowRight,
  CheckCircle2,
  FileText,
  History,
  Send,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { Bar, BarChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { z } from "zod";
import { Button } from "@/components/ui/Button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/Card";
import { EmptyState, ErrorAlert, LoadingSkeleton } from "@/components/ui/StateViews";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { useToast } from "@/components/ui/ToastProvider";
import {
  useGatewayLimitsQuery,
  useReadyHealthQuery,
  useResearchHistoryQuery,
  useSavedReportsQuery,
} from "@/hooks/useResearchQueries";
import { useAuth } from "@/lib/auth";
import { formatDateTime, formatDurationSeconds } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { ApiError } from "@/services/apiClient";
import { researchApi } from "@/services/researchApi";
import type { GatewayResponse } from "@/types/api";

const EXAMPLE_PROMPTS = [
  "Compare PostgreSQL MVCC vacuum tuning strategies vs partitioned tables for high-write OLTP workloads.",
  "Analyze retrieval-augmented generation evaluation frameworks (RAGAS, TruLens, DeepEval) for enterprise QA.",
  "Evaluate FastAPI async SQLAlchemy connection pooling vs synchronous worker concurrency under burst traffic.",
];

export function ResearchHomePage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { getAuthHeaders } = useAuth();
  const { t, locale } = useI18n();
  const { pushToast } = useToast();
  const [gatewayPreview, setGatewayPreview] = useState<GatewayResponse | null>(null);
  const [submitError, setSubmitError] = useState<unknown>(null);

  const limitsQuery = useGatewayLimitsQuery();
  const healthQuery = useReadyHealthQuery();
  const historyQuery = useResearchHistoryQuery({ limit: 5, offset: 0, sort_by: "created_at", sort_order: "desc" });
  const reportsQuery = useSavedReportsQuery({ limit: 4, offset: 0, sort_by: "generated_at", sort_order: "desc" });

  const minLen = limitsQuery.data?.min_input_length ?? 2;
  const maxLen = limitsQuery.data?.max_input_length ?? 2000;

  const formSchema = useMemo(
    () =>
      z.object({
        message: z
          .string()
          .transform((v) => v.trim())
          .refine((v) => v.length >= minLen, {
            message:
              locale === "hi"
                ? `कम से कम ${minLen} अक्षर आवश्यक हैं।`
                : `Enter at least ${minLen} non-whitespace characters.`,
          })
          .refine((v) => v.length <= maxLen, {
            message:
              locale === "hi"
                ? `अधिकतम ${maxLen} अक्षर अनुमत हैं।`
                : `Research objective cannot exceed ${maxLen} characters.`,
          }),
      }),
    [minLen, maxLen, locale],
  );

  const {
    register,
    handleSubmit,
    setValue,
    setFocus,
    watch,
    formState: { errors },
  } = useForm<{ message: string }>({
    resolver: zodResolver(formSchema),
    defaultValues: { message: "" },
  });

  const currentMessage = watch("message") ?? "";
  const trimmedLen = currentMessage.trim().length;

  const validateMutation = useMutation({
    mutationFn: (message: string) =>
      researchApi.validateGatewayInput({ message }, getAuthHeaders()),
    onSuccess: (res) => {
      setGatewayPreview(res);
      setSubmitError(null);
    },
    onError: (err) => {
      setSubmitError(err);
    },
  });

  const startMutation = useMutation({
    mutationFn: (message: string) => {
      const idemKey =
        typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
          ? `ui-${crypto.randomUUID()}`
          : undefined;
      return researchApi.startResearch({ message }, getAuthHeaders(), idemKey);
    },
    onSuccess: (res) => {
      setSubmitError(null);
      setGatewayPreview(null);
      void queryClient.invalidateQueries({ queryKey: ["research-history"] });
      pushToast(
        locale === "hi" ? "अनुसंधान कार्य प्रारंभ हो गया" : "Research execution started.",
        "success",
      );
      navigate(`/research/${res.execution_id}`);
    },
    onError: (err) => {
      setSubmitError(err);
    },
  });

  const onSubmitResearch = handleSubmit((data) => {
    setGatewayPreview(null);
    startMutation.mutate(data.message);
  });

  const onCheckGate = handleSubmit((data) => {
    validateMutation.mutate(data.message);
  });

  const stats = historyQuery.data?.summary;
  const chartData = useMemo(() => {
    if (!stats || stats.total === 0) {
      return [];
    }
    return [
      { label: "Completed", count: stats.completed },
      { label: "Partial", count: stats.partial },
      { label: "Active", count: stats.active },
      { label: "Failed", count: stats.failed },
      { label: "Cancelled", count: stats.cancelled },
    ].filter((d) => d.count > 0 || stats.total > 0);
  }, [stats]);

  const eligibilityFeedback = useMemo(() => {
    if (!(submitError instanceof ApiError) || submitError.code !== "RESEARCH_NOT_ELIGIBLE") {
      return null;
    }
    const intent = submitError.details?.intent;
    const requiresClarification = Boolean(submitError.details?.requires_clarification);
    return {
      intent: typeof intent === "string" ? intent : null,
      requiresClarification,
      message: submitError.message,
      requestId: submitError.requestId,
    };
  }, [submitError]);

  return (
    <div className="space-y-8">
      {/* Hero + Research Goal Submission */}
      <section aria-labelledby="home-hero-heading">
        <Card className="overflow-hidden">
          <CardContent className="p-6 sm:p-8">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="inline-flex items-center gap-2 rounded-full border border-[var(--border-subtle)] bg-[var(--accent-soft)] px-3 py-1 text-xs font-medium text-[var(--accent-text)]">
                <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{t("brandTagline")}</span>
              </div>

              {healthQuery.data ? (
                <Link
                  to="/health"
                  className="inline-flex items-center gap-2 text-xs text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                >
                  <StatusBadge status={healthQuery.data.status} />
                  <span>
                    DB: {healthQuery.data.dependencies.database?.status ?? "unknown"}
                  </span>
                </Link>
              ) : healthQuery.isError ? (
                <Link
                  to="/health"
                  className="inline-flex items-center gap-2 text-xs text-[var(--status-error-fg)]"
                >
                  <StatusBadge status="unready" />
                </Link>
              ) : null}
            </div>

            <h1
              id="home-hero-heading"
              className="mt-4 text-2xl font-bold tracking-tight text-[var(--text-primary)] sm:text-3xl"
            >
              {t("homeTitle")}
            </h1>
            <p className="mt-2 max-w-3xl text-sm text-[var(--text-secondary)] sm:text-base">
              {t("homeSubtitle")}
            </p>

            <form onSubmit={onSubmitResearch} className="mt-6 space-y-4" noValidate>
              <div>
                <div className="mb-1.5 flex items-center justify-between">
                  <label
                    htmlFor="research-goal-input"
                    className="text-sm font-medium text-[var(--text-primary)]"
                  >
                    {t("goalLabel")}
                  </label>
                  <span
                    className="tabular-nums text-xs text-[var(--text-muted)]"
                    aria-live="polite"
                  >
                    {t("charCount")}: {trimmedLen} / {maxLen}
                  </span>
                </div>
                <textarea
                  id="research-goal-input"
                  rows={4}
                  placeholder={t("goalPlaceholder")}
                  aria-invalid={Boolean(errors.message)}
                  aria-describedby={errors.message ? "goal-input-error" : "goal-input-help"}
                  onKeyDown={(e) => {
                    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
                      e.preventDefault();
                      void onSubmitResearch();
                    }
                  }}
                  className="w-full rounded-xl border border-[var(--border-strong)] bg-[var(--bg-app)] px-4 py-3 text-sm text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[var(--accent)] focus:outline-none"
                  {...register("message")}
                />
                {errors.message ? (
                  <p
                    id="goal-input-error"
                    role="alert"
                    className="mt-1.5 text-xs font-medium text-[var(--status-error-fg)]"
                  >
                    {errors.message.message}
                  </p>
                ) : (
                  <p id="goal-input-help" className="mt-1.5 text-xs text-[var(--text-muted)]">
                    Press Ctrl+Enter (Cmd+Enter on Mac) to start execution immediately.
                  </p>
                )}
              </div>

              {eligibilityFeedback ? (
                <div
                  role="status"
                  className="rounded-xl border border-[var(--status-warn-border)] bg-[var(--status-warn-bg)] p-4 text-sm text-[var(--status-warn-fg)]"
                >
                  <div className="flex flex-wrap items-center gap-2 font-semibold">
                    <span>
                      {eligibilityFeedback.requiresClarification
                        ? "Clarification Requested by Input Gateway"
                        : "Request Not Eligible for Autonomous Execution"}
                    </span>
                    {eligibilityFeedback.intent ? (
                      <span className="rounded border border-current/30 px-1.5 py-0.5 font-mono text-xs">
                        {eligibilityFeedback.intent}
                      </span>
                    ) : null}
                  </div>
                  <p className="mt-1">{eligibilityFeedback.message}</p>
                </div>
              ) : submitError ? (
                <ErrorAlert error={submitError} />
              ) : null}

              {gatewayPreview ? (
                <div
                  role="status"
                  className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-4 text-sm"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <ShieldCheck className="h-4 w-4 text-[var(--accent-text)]" aria-hidden="true" />
                    <span className="font-semibold text-[var(--text-primary)]">
                      Gateway Verdict:
                    </span>
                    <StatusBadge
                      status={gatewayPreview.research_allowed ? "COMPLETED" : "PARTIAL"}
                    />
                    {gatewayPreview.intent ? (
                      <span className="rounded bg-[var(--bg-surface)] px-2 py-0.5 font-mono text-xs text-[var(--text-secondary)]">
                        {gatewayPreview.intent}
                      </span>
                    ) : null}
                  </div>
                  <p className="mt-1.5 text-[var(--text-secondary)]">
                    {gatewayPreview.response_message}
                  </p>
                </div>
              ) : null}

              <div className="flex flex-wrap items-center gap-3">
                <Button
                  type="submit"
                  size="lg"
                  loading={startMutation.isPending}
                  disabled={validateMutation.isPending}
                >
                  <Send className="h-4 w-4" aria-hidden="true" />
                  {startMutation.isPending ? t("startingResearch") : t("startResearch")}
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="lg"
                  onClick={() => void onCheckGate()}
                  loading={validateMutation.isPending}
                  disabled={startMutation.isPending}
                >
                  {validateMutation.isPending ? t("validatingInput") : t("validateOnly")}
                </Button>
              </div>
            </form>

            {/* Example Objectives */}
            <div className="mt-6 border-t border-[var(--border-subtle)] pt-5">
              <p className="mb-2.5 text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                {t("suggestedPrompts")}
              </p>
              <div className="flex flex-wrap gap-2">
                {EXAMPLE_PROMPTS.map((prompt) => (
                  <button
                    key={prompt}
                    type="button"
                    onClick={() => {
                      setValue("message", prompt, { shouldValidate: true });
                      setGatewayPreview(null);
                      setSubmitError(null);
                      setFocus("message");
                    }}
                    className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-3 py-1.5 text-left text-xs text-[var(--text-secondary)] transition-colors hover:border-[var(--accent)] hover:text-[var(--text-primary)] cursor-pointer"
                  >
                    {prompt}
                  </button>
                ))}
              </div>
            </div>
          </CardContent>
        </Card>
      </section>

      {/* Workspace Statistics (only backed by actual scoped history) */}
      {stats && stats.total > 0 ? (
        <section aria-labelledby="home-stats-heading">
          <div className="mb-3 flex items-center justify-between">
            <h2 id="home-stats-heading" className="text-base font-semibold text-[var(--text-primary)]">
              {t("workspaceStats")}
            </h2>
          </div>
          <div className="grid gap-4 lg:grid-cols-3">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:col-span-2">
              {[
                { label: "Total Executions", value: stats.total },
                { label: "Completed", value: stats.completed },
                { label: "Partial", value: stats.partial },
                { label: "Active", value: stats.active },
                { label: "Failed", value: stats.failed },
                { label: "Cancelled", value: stats.cancelled },
              ].map((kpi) => (
                <Card key={kpi.label}>
                  <CardContent className="p-4">
                    <p className="text-xs font-medium text-[var(--text-muted)]">{kpi.label}</p>
                    <p className="tabular-nums mt-1 text-2xl font-bold text-[var(--text-primary)]">
                      {kpi.value}
                    </p>
                  </CardContent>
                </Card>
              ))}
            </div>

            <Card>
              <CardHeader className="py-3">
                <CardTitle className="text-sm">Execution Outcome Distribution</CardTitle>
              </CardHeader>
              <CardContent className="h-44 p-3">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={chartData}>
                    <XAxis dataKey="label" tick={{ fontSize: 11 }} />
                    <YAxis allowDecimals={false} tick={{ fontSize: 11 }} width={28} />
                    <Tooltip />
                    <Bar dataKey="count" fill="var(--accent)" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </CardContent>
            </Card>
          </div>
        </section>
      ) : null}

      {/* Recent Research & Quick Access Saved Reports */}
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <div>
              <CardTitle>{t("recentActivity")}</CardTitle>
              <CardDescription>Latest executions in your active session scope</CardDescription>
            </div>
            <Link
              to="/history"
              className="inline-flex items-center gap-1 text-xs font-medium text-[var(--accent-text)] hover:underline"
            >
              <span>{t("openAllHistory")}</span>
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
          </CardHeader>
          <CardContent>
            {historyQuery.isLoading ? (
              <LoadingSkeleton rows={3} />
            ) : historyQuery.isError ? (
              <ErrorAlert error={historyQuery.error} onRetry={() => void historyQuery.refetch()} />
            ) : !historyQuery.data || historyQuery.data.executions.length === 0 ? (
              <EmptyState
                title={t("emptyHistory")}
                description="Submit a research objective above to start your first execution."
                icon={<History className="h-6 w-6" aria-hidden="true" />}
              />
            ) : (
              <ul className="divide-y divide-[var(--border-subtle)]">
                {historyQuery.data.executions.map((item) => (
                  <li key={item.execution_id} className="py-3 first:pt-0 last:pb-0">
                    <Link
                      to={`/research/${item.execution_id}`}
                      className="group block rounded-lg p-1.5 -mx-1.5 hover:bg-[var(--bg-elevated)]"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <p className="line-clamp-2 text-sm font-medium text-[var(--text-primary)] group-hover:text-[var(--accent-text)]">
                          {item.objective}
                        </p>
                        <StatusBadge status={item.status} />
                      </div>
                      <div className="mt-1.5 flex flex-wrap items-center gap-3 text-xs text-[var(--text-muted)] tabular-nums">
                        <span>{formatDateTime(item.created_at, locale)}</span>
                        <span>Duration: {formatDurationSeconds(item.duration_seconds)}</span>
                        <span>Sources: {item.source_count}</span>
                        {item.has_report ? (
                          <span className="inline-flex items-center gap-1 text-emerald-700 dark:text-emerald-400">
                            <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                            Report ready
                          </span>
                        ) : null}
                      </div>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <div>
              <CardTitle>{t("recentReports")}</CardTitle>
              <CardDescription>Persisted evidence-backed research reports</CardDescription>
            </div>
            <Link
              to="/reports"
              className="inline-flex items-center gap-1 text-xs font-medium text-[var(--accent-text)] hover:underline"
            >
              <span>{t("openAllReports")}</span>
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
          </CardHeader>
          <CardContent>
            {reportsQuery.isLoading ? (
              <LoadingSkeleton rows={3} />
            ) : reportsQuery.isError ? (
              <ErrorAlert error={reportsQuery.error} onRetry={() => void reportsQuery.refetch()} />
            ) : !reportsQuery.data || reportsQuery.data.reports.length === 0 ? (
              <EmptyState
                title={t("emptyReports")}
                description="Completed research workflows automatically persist structured reports here."
                icon={<FileText className="h-6 w-6" aria-hidden="true" />}
              />
            ) : (
              <ul className="divide-y divide-[var(--border-subtle)]">
                {reportsQuery.data.reports.map((rep) => (
                  <li key={rep.report_id} className="py-3 first:pt-0 last:pb-0">
                    <Link
                      to={`/reports/${rep.report_id}`}
                      className="group block rounded-lg p-1.5 -mx-1.5 hover:bg-[var(--bg-elevated)]"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <p className="line-clamp-1 text-sm font-medium text-[var(--text-primary)] group-hover:text-[var(--accent-text)]">
                          {rep.title}
                        </p>
                        <StatusBadge status={rep.status} />
                      </div>
                      <p className="mt-0.5 line-clamp-1 text-xs text-[var(--text-secondary)]">
                        {rep.research_goal}
                      </p>
                      <div className="mt-1.5 flex flex-wrap items-center gap-3 text-xs text-[var(--text-muted)] tabular-nums">
                        <span>{formatDateTime(rep.generated_at, locale)}</span>
                        <span>Coverage: {rep.quality_summary.evidence_coverage_pct.toFixed(0)}%</span>
                        <span>
                          Valid Citations: {rep.citation_valid_count}/
                          {rep.citation_valid_count + rep.citation_invalid_count}
                        </span>
                      </div>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
