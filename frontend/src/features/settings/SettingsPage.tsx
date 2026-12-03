import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { KeyRound, LogOut, ShieldCheck } from "lucide-react";
import { LanguageSwitcher, ThemeSwitcher } from "@/components/layout/ThemeLanguageControls";
import { Button } from "@/components/ui/Button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/Card";
import { ErrorAlert, LoadingSkeleton } from "@/components/ui/StateViews";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { useToast } from "@/components/ui/ToastProvider";
import { useGatewayLimitsQuery, useReadyHealthQuery } from "@/hooks/useResearchQueries";
import { useAuth } from "@/lib/auth";
import { formatDateTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { useTheme } from "@/lib/theme";
import { researchApi } from "@/services/researchApi";

export function SettingsPage() {
  const { auth, setSessionToken, setSignedBearerToken, setOperatorApiKey, clearSessionAuth } =
    useAuth();
  const { mode, resolvedTheme } = useTheme();
  const { t, locale } = useI18n();
  const { pushToast } = useToast();
  const queryClient = useQueryClient();

  const limitsQuery = useGatewayLimitsQuery();
  const healthQuery = useReadyHealthQuery();

  const [sessionInput, setSessionInput] = useState(auth.sessionToken);
  const [subjectInput, setSubjectInput] = useState(auth.bearerSubject || "");
  const [diagKeyInput, setDiagKeyInput] = useState(auth.operatorApiKey);

  const issueTokenMutation = useMutation({
    mutationFn: (subject: string) =>
      researchApi.issueSessionToken({ subject: subject.trim(), role: "user" }),
    onSuccess: (res) => {
      setSignedBearerToken({
        token: res.token,
        subject: res.subject,
        role: res.role,
        expiresAt: res.expires_at,
      });
      void queryClient.invalidateQueries();
      pushToast(`Signed session issued for ${res.subject}.`, "success");
    },
  });

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <div>
            <CardTitle>{t("navSettings")}</CardTitle>
            <CardDescription>
              Appearance, language, active session identity, and verified backend capabilities
            </CardDescription>
          </div>
        </CardHeader>
        <CardContent className="space-y-6">
          {/* Theme & Language Preferences */}
          <div className="grid gap-4 md:grid-cols-2">
            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-app)] p-4">
              <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                {t("themeLabel")}
              </h2>
              <p className="mt-1 text-xs text-[var(--text-muted)]">
                Active mode: <strong>{mode}</strong> ({resolvedTheme}). Auto mode uses Light theme
                from 06:00 to 18:00 and Dark theme from 18:00 to 06:00 local time.
              </p>
              <div className="mt-3">
                <ThemeSwitcher />
              </div>
            </div>

            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-app)] p-4">
              <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                {t("languageLabel")}
              </h2>
              <p className="mt-1 text-xs text-[var(--text-muted)]">
                Switch UI controls and accessibility landmarks between English and Hindi (हिन्दी).
              </p>
              <div className="mt-3">
                <LanguageSwitcher />
              </div>
            </div>
          </div>

          {/* Session & Authorization Controls */}
          <div className="space-y-4 rounded-xl border border-[var(--border-subtle)] p-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <ShieldCheck className="h-5 w-5 text-[var(--accent-text)]" aria-hidden="true" />
                <div>
                  <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                    Caller Authentication & Session Scope
                  </h2>
                  <p className="text-xs text-[var(--text-muted)]">
                    Stored strictly in browser sessionStorage (cleared when tab closes; never
                    persisted to backend secrets).
                  </p>
                </div>
              </div>
              {auth.mode !== "anonymous" ? (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => {
                    clearSessionAuth();
                    setSessionInput("");
                    setSubjectInput("");
                    setDiagKeyInput("");
                    void queryClient.invalidateQueries();
                    pushToast("Session credentials cleared.", "info");
                  }}
                >
                  <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
                  Clear Credentials
                </Button>
              ) : null}
            </div>

            <div className="rounded-lg bg-[var(--bg-elevated)] px-3 py-2 text-xs text-[var(--text-secondary)]">
              Current scope:{" "}
              <strong className="text-[var(--text-primary)]">
                {auth.mode === "bearer_token"
                  ? `Signed Bearer (${auth.bearerSubject}, expires ${formatDateTime(
                      auth.bearerExpiresAt,
                      locale,
                    )})`
                  : auth.mode === "session_token"
                    ? "Custom X-Session-Token"
                    : "Anonymous"}
              </strong>
            </div>

            <div className="grid gap-4 md:grid-cols-2">
              <form
                className="space-y-2"
                onSubmit={(e) => {
                  e.preventDefault();
                  setSessionToken(sessionInput);
                  void queryClient.invalidateQueries();
                  pushToast("Session token updated.", "success");
                }}
              >
                <label
                  htmlFor="x-session-token-input"
                  className="block text-xs font-semibold text-[var(--text-primary)]"
                >
                  Optional X-Session-Token (Workspace Isolation)
                </label>
                <div className="flex gap-2">
                  <input
                    id="x-session-token-input"
                    type="password"
                    value={sessionInput}
                    onChange={(e) => setSessionInput(e.target.value)}
                    placeholder="Enter workspace session token..."
                    className="h-9 flex-1 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-app)] px-3 text-xs text-[var(--text-primary)]"
                  />
                  <Button type="submit" size="sm" variant="secondary">
                    Save
                  </Button>
                </div>
              </form>

              <form
                className="space-y-2"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (!subjectInput.trim()) return;
                  issueTokenMutation.mutate(subjectInput);
                }}
              >
                <label
                  htmlFor="signed-subject-input"
                  className="block text-xs font-semibold text-[var(--text-primary)]"
                >
                  Issue Signed Expiring Bearer Token ({"/api/v1/auth/token"})
                </label>
                <div className="flex gap-2">
                  <input
                    id="signed-subject-input"
                    type="text"
                    value={subjectInput}
                    onChange={(e) => setSubjectInput(e.target.value)}
                    placeholder="User identifier (e.g. researcher-1)"
                    disabled={limitsQuery.data?.auth_tokens_enabled === false}
                    className="h-9 flex-1 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-app)] px-3 text-xs text-[var(--text-primary)] disabled:opacity-50"
                  />
                  <Button
                    type="submit"
                    size="sm"
                    loading={issueTokenMutation.isPending}
                    disabled={
                      !subjectInput.trim() || limitsQuery.data?.auth_tokens_enabled === false
                    }
                  >
                    <KeyRound className="h-3.5 w-3.5" aria-hidden="true" />
                    Issue
                  </Button>
                </div>
                {limitsQuery.data?.auth_tokens_enabled === false ? (
                  <p className="text-[11px] text-[var(--text-muted)]">
                    Disabled on backend (`AUTH_SIGNING_SECRET` not configured).
                  </p>
                ) : null}
                {issueTokenMutation.isError ? (
                  <ErrorAlert error={issueTokenMutation.error} />
                ) : null}
              </form>
            </div>

            <form
              className="space-y-2 border-t border-[var(--border-subtle)] pt-4"
              onSubmit={(e) => {
                e.preventDefault();
                setOperatorApiKey(diagKeyInput);
                void queryClient.invalidateQueries({ queryKey: ["system-metrics"] });
                void queryClient.invalidateQueries({ queryKey: ["system-diagnostics"] });
                pushToast("Diagnostics API key updated in session.", "success");
              }}
            >
              <label
                htmlFor="diag-api-key-input"
                className="block text-xs font-semibold text-[var(--text-primary)]"
              >
                Operator Diagnostics Key (`X-API-Key` for System Health Metrics)
              </label>
              <div className="flex max-w-md gap-2">
                <input
                  id="diag-api-key-input"
                  type="password"
                  value={diagKeyInput}
                  onChange={(e) => setDiagKeyInput(e.target.value)}
                  placeholder="Optional operator diagnostics API key..."
                  className="h-9 flex-1 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-app)] px-3 text-xs text-[var(--text-primary)]"
                />
                <Button type="submit" size="sm" variant="secondary">
                  Apply
                </Button>
              </div>
            </form>
          </div>

          {/* Read-only Runtime Limits & Provider Status */}
          <div className="rounded-xl border border-[var(--border-subtle)] p-5">
            <h2 className="text-sm font-semibold text-[var(--text-primary)]">
              Backend Limits & Service Status (Read-Only)
            </h2>
            {limitsQuery.isLoading || healthQuery.isLoading ? (
              <div className="mt-3">
                <LoadingSkeleton rows={2} />
              </div>
            ) : limitsQuery.isError ? (
              <div className="mt-3">
                <ErrorAlert error={limitsQuery.error} />
              </div>
            ) : limitsQuery.data ? (
              <dl className="mt-3 grid gap-3 text-xs sm:grid-cols-2 lg:grid-cols-4">
                <div className="rounded-lg bg-[var(--bg-app)] p-3">
                  <dt className="text-[var(--text-muted)]">Goal Length Bounds</dt>
                  <dd className="tabular-nums mt-1 font-semibold text-[var(--text-primary)]">
                    {limitsQuery.data.min_input_length} – {limitsQuery.data.max_input_length} chars
                  </dd>
                </div>
                <div className="rounded-lg bg-[var(--bg-app)] p-3">
                  <dt className="text-[var(--text-muted)]">Max Tasks / Execution</dt>
                  <dd className="tabular-nums mt-1 font-semibold text-[var(--text-primary)]">
                    {limitsQuery.data.max_tasks_per_plan} tasks ·{" "}
                    {limitsQuery.data.max_execution_duration_seconds}s
                  </dd>
                </div>
                <div className="rounded-lg bg-[var(--bg-app)] p-3">
                  <dt className="text-[var(--text-muted)]">Rate Limit Window</dt>
                  <dd className="tabular-nums mt-1 font-semibold text-[var(--text-primary)]">
                    {limitsQuery.data.rate_limit_research_requests} research /{" "}
                    {limitsQuery.data.rate_limit_window_seconds}s
                  </dd>
                </div>
                <div className="rounded-lg bg-[var(--bg-app)] p-3">
                  <dt className="text-[var(--text-muted)]">Providers</dt>
                  <dd className="mt-1 flex flex-wrap gap-1.5">
                    <StatusBadge
                      status={healthQuery.data?.dependencies.gemini?.status ?? "degraded"}
                    />
                    <StatusBadge
                      status={healthQuery.data?.dependencies.tavily?.status ?? "degraded"}
                    />
                  </dd>
                </div>
              </dl>
            ) : null}
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
