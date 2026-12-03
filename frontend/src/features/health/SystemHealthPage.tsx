import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { KeyRound, RefreshCw, ServerCog } from "lucide-react";
import { Bar, BarChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Button } from "@/components/ui/Button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/Card";
import { EmptyState, ErrorAlert, LoadingSkeleton } from "@/components/ui/StateViews";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { queryKeys, useReadyHealthQuery } from "@/hooks/useResearchQueries";
import { useAuth } from "@/lib/auth";
import { ApiError } from "@/services/apiClient";
import { researchApi } from "@/services/researchApi";

export function SystemHealthPage() {
  const { auth, setOperatorApiKey, getDiagnosticsHeaders } = useAuth();
  const queryClient = useQueryClient();
  const [apiKeyDraft, setApiKeyDraft] = useState(auth.operatorApiKey);
  const [lastCheckedAt, setLastCheckedAt] = useState<string>(() => new Date().toLocaleTimeString());

  const liveQuery = useQuery({
    queryKey: queryKeys.healthLive,
    queryFn: ({ signal }) => researchApi.getLiveHealth(signal),
  });
  const readyQuery = useReadyHealthQuery();

  const diagHeaderScope = auth.operatorApiKey ? "key-set" : auth.bearerRole || "none";
  const metricsQuery = useQuery({
    queryKey: queryKeys.systemMetrics(diagHeaderScope),
    queryFn: ({ signal }) => researchApi.getSystemMetrics(getDiagnosticsHeaders(), signal),
    retry: false,
  });
  const diagnosticsQuery = useQuery({
    queryKey: queryKeys.systemDiagnostics(diagHeaderScope),
    queryFn: ({ signal }) => researchApi.getSystemDiagnostics(getDiagnosticsHeaders(), signal),
    retry: false,
  });

  const handleRefresh = () => {
    setLastCheckedAt(new Date().toLocaleTimeString());
    void liveQuery.refetch();
    void readyQuery.refetch();
    void metricsQuery.refetch();
    void diagnosticsQuery.refetch();
  };

  const metricsErr = metricsQuery.error instanceof ApiError ? metricsQuery.error : null;
  const needsOperatorAuth = Boolean(
    metricsErr && (metricsErr.status === 401 || metricsErr.status === 403),
  );

  const metrics = metricsQuery.data?.metrics;
  const statusGroupChart = metrics
    ? Object.entries(metrics.http_requests_by_status_group).map(([group, count]) => ({
        group,
        count,
      }))
    : [];

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <div className="flex items-start gap-2.5">
            <ServerCog className="mt-0.5 h-5 w-5 text-[var(--accent-text)]" aria-hidden="true" />
            <div>
              <CardTitle>System Health & Operational Diagnostics</CardTitle>
              <CardDescription className="tabular-nums">
                Last checked: {lastCheckedAt}
              </CardDescription>
            </div>
          </div>
          <Button size="sm" variant="outline" onClick={handleRefresh}>
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            Refresh Probes
          </Button>
        </CardHeader>

        <CardContent className="space-y-6">
          {/* Liveness & Readiness Cards */}
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-app)] p-4">
              <p className="text-xs text-[var(--text-muted)]">API Liveness (/health/live)</p>
              <div className="mt-2">
                {liveQuery.isLoading ? (
                  <LoadingSkeleton rows={1} />
                ) : liveQuery.isError ? (
                  <StatusBadge status="unhealthy" />
                ) : (
                  <StatusBadge status={liveQuery.data?.status} />
                )}
              </div>
            </div>

            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-app)] p-4">
              <p className="text-xs text-[var(--text-muted)]">Database Readiness</p>
              <div className="mt-2 flex items-center gap-2">
                <StatusBadge
                  status={
                    readyQuery.data?.dependencies.database?.status ??
                    (readyQuery.isError ? "unhealthy" : "unknown")
                  }
                />
                {readyQuery.data?.dependencies.database?.details?.backend ? (
                  <span className="font-mono text-xs text-[var(--text-secondary)]">
                    {String(readyQuery.data.dependencies.database.details.backend)}
                  </span>
                ) : null}
              </div>
            </div>

            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-app)] p-4">
              <p className="text-xs text-[var(--text-muted)]">Gemini LLM Provider</p>
              <div className="mt-2">
                <StatusBadge status={readyQuery.data?.dependencies.gemini?.status ?? "degraded"} />
              </div>
            </div>

            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-app)] p-4">
              <p className="text-xs text-[var(--text-muted)]">Tavily Search Provider</p>
              <div className="mt-2">
                <StatusBadge status={readyQuery.data?.dependencies.tavily?.status ?? "degraded"} />
              </div>
            </div>
          </div>

          {readyQuery.isError ? (
            <ErrorAlert error={readyQuery.error} title="Readiness Probe Failed" />
          ) : null}

          {/* Operator Protected Telemetry */}
          {needsOperatorAuth ? (
            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-5">
              <div className="flex items-start gap-3">
                <KeyRound className="mt-0.5 h-5 w-5 text-[var(--accent-text)]" aria-hidden="true" />
                <div className="flex-1 space-y-3">
                  <div>
                    <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                      Operator Authentication Required for Metrics & Diagnostics
                    </h2>
                    <p className="mt-1 text-xs text-[var(--text-secondary)]">
                      The backend protects `/api/v1/system/metrics` and `/api/v1/system/diagnostics`.
                      Provide your operator `X-API-Key` for this browser session to inspect safe
                      runtime telemetry.
                    </p>
                  </div>
                  <form
                    className="flex flex-wrap gap-2"
                    onSubmit={(e) => {
                      e.preventDefault();
                      setOperatorApiKey(apiKeyDraft);
                      void queryClient.invalidateQueries({ queryKey: ["system-metrics"] });
                      void queryClient.invalidateQueries({ queryKey: ["system-diagnostics"] });
                    }}
                  >
                    <label htmlFor="health-diag-key" className="sr-only">
                      Operator API Key
                    </label>
                    <input
                      id="health-diag-key"
                      type="password"
                      value={apiKeyDraft}
                      onChange={(e) => setApiKeyDraft(e.target.value)}
                      placeholder="Enter X-API-Key..."
                      className="h-9 w-72 max-w-full rounded-lg border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 text-xs text-[var(--text-primary)]"
                    />
                    <Button type="submit" size="sm">
                      Authenticate Diagnostics
                    </Button>
                  </form>
                </div>
              </div>
            </div>
          ) : metricsQuery.isLoading || diagnosticsQuery.isLoading ? (
            <LoadingSkeleton rows={3} />
          ) : metricsQuery.isError ? (
            <ErrorAlert error={metricsQuery.error} onRetry={() => void metricsQuery.refetch()} />
          ) : metrics && diagnosticsQuery.data ? (
            <div className="space-y-6">
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
                {[
                  { label: "HTTP Requests", value: metrics.http_requests_total },
                  { label: "Rate Limit 429s", value: metrics.rate_limit_exceeded_total },
                  { label: "Executions Done", value: metrics.executions_completed },
                  { label: "Executions Failed", value: metrics.executions_failed },
                  { label: "Tool Calls", value: metrics.tool_calls_total },
                  { label: "LLM Tokens", value: metrics.llm_total_tokens },
                ].map((m) => (
                  <div
                    key={m.label}
                    className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-app)] p-3.5"
                  >
                    <p className="text-xs text-[var(--text-muted)]">{m.label}</p>
                    <p className="tabular-nums mt-1 text-xl font-bold text-[var(--text-primary)]">
                      {m.value}
                    </p>
                  </div>
                ))}
              </div>

              <div className="grid gap-6 lg:grid-cols-12">
                {statusGroupChart.length > 0 ? (
                  <Card className="lg:col-span-5">
                    <CardHeader className="py-3">
                      <CardTitle className="text-sm">HTTP Status Group Distribution</CardTitle>
                    </CardHeader>
                    <CardContent className="h-48 p-3">
                      <ResponsiveContainer width="100%" height="100%">
                        <BarChart data={statusGroupChart}>
                          <XAxis dataKey="group" tick={{ fontSize: 11 }} />
                          <YAxis allowDecimals={false} tick={{ fontSize: 11 }} width={30} />
                          <Tooltip />
                          <Bar dataKey="count" fill="var(--accent)" radius={[4, 4, 0, 0]} />
                        </BarChart>
                      </ResponsiveContainer>
                    </CardContent>
                  </Card>
                ) : null}

                <Card className={statusGroupChart.length > 0 ? "lg:col-span-7" : "lg:col-span-12"}>
                  <CardHeader className="py-3">
                    <CardTitle className="text-sm">Sanitized Runtime Diagnostics</CardTitle>
                  </CardHeader>
                  <CardContent className="space-y-3 text-xs">
                    <div className="grid gap-2 sm:grid-cols-2">
                      <p>
                        Environment:{" "}
                        <strong className="font-mono">{diagnosticsQuery.data.environment}</strong>
                      </p>
                      <p>
                        Worker ID:{" "}
                        <strong className="font-mono">{diagnosticsQuery.data.worker_id}</strong>
                      </p>
                      <p>
                        DB Backend:{" "}
                        <strong className="font-mono">{diagnosticsQuery.data.database_backend}</strong>
                      </p>
                      <p>
                        Active Executions:{" "}
                        <strong className="tabular-nums">{diagnosticsQuery.data.active_executions}</strong>
                      </p>
                    </div>

                    {diagnosticsQuery.data.recent_spans.length > 0 ? (
                      <div className="overflow-x-auto rounded-lg border border-[var(--border-subtle)]">
                        <table className="w-full border-collapse text-left text-[11px]">
                          <thead>
                            <tr className="bg-[var(--bg-elevated)] text-[var(--text-muted)]">
                              <th scope="col" className="px-3 py-2">Span</th>
                              <th scope="col" className="px-3 py-2">Trace ID</th>
                              <th scope="col" className="px-3 py-2">Duration</th>
                              <th scope="col" className="px-3 py-2">Status</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-[var(--border-subtle)] font-mono">
                            {diagnosticsQuery.data.recent_spans.slice(-8).reverse().map((s) => (
                              <tr key={s.span_id}>
                                <td className="px-3 py-1.5">{s.name}</td>
                                <td className="px-3 py-1.5">{s.trace_id.slice(0, 12)}...</td>
                                <td className="px-3 py-1.5 tabular-nums">
                                  {s.duration_ms !== null ? `${s.duration_ms} ms` : "—"}
                                </td>
                                <td className="px-3 py-1.5">{s.status}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    ) : (
                      <EmptyState title="No Recent Trace Spans" />
                    )}
                  </CardContent>
                </Card>
              </div>
            </div>
          ) : null}
        </CardContent>
      </Card>
    </div>
  );
}
