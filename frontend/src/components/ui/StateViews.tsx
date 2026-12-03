import type { ReactNode } from "react";
import { AlertCircle, Inbox, RefreshCw, ShieldAlert } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { useI18n } from "@/lib/i18n";
import { ApiError } from "@/services/apiClient";

export function LoadingSkeleton({ rows = 3 }: { rows?: number }) {
  return (
    <div className="space-y-3" role="status" aria-live="polite" aria-label="Loading">
      {Array.from({ length: rows }).map((_, idx) => (
        <div
          key={idx}
          className="h-14 w-full animate-pulse rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-elevated)]"
        />
      ))}
    </div>
  );
}

export function EmptyState({
  title,
  description,
  action,
  icon,
}: {
  title: string;
  description?: string;
  action?: ReactNode;
  icon?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] px-6 py-10 text-center">
      <div className="mb-3 rounded-full bg-[var(--bg-elevated)] p-3 text-[var(--text-muted)]">
        {icon ?? <Inbox className="h-6 w-6" aria-hidden="true" />}
      </div>
      <h3 className="text-sm font-semibold text-[var(--text-primary)]">{title}</h3>
      {description ? (
        <p className="mt-1 max-w-md text-sm text-[var(--text-muted)]">{description}</p>
      ) : null}
      {action ? <div className="mt-4">{action}</div> : null}
    </div>
  );
}

export function ErrorAlert({
  error,
  title,
  onRetry,
}: {
  error: unknown;
  title?: string;
  onRetry?: () => void;
}) {
  const { t } = useI18n();
  const apiErr = error instanceof ApiError ? error : null;
  const code = apiErr?.code ?? "REQUEST_ERROR";
  const message =
    apiErr?.message ??
    (error instanceof Error ? error.message : "An unexpected error occurred.");
  const isAuthErr = apiErr ? apiErr.status === 401 || apiErr.status === 403 : false;

  return (
    <div
      role="alert"
      className="rounded-xl border border-[var(--status-error-border)] bg-[var(--status-error-bg)] p-4 text-[var(--status-error-fg)]"
    >
      <div className="flex items-start gap-3">
        {isAuthErr ? (
          <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0" aria-hidden="true" />
        ) : (
          <AlertCircle className="mt-0.5 h-5 w-5 shrink-0" aria-hidden="true" />
        )}
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-sm font-semibold">
              {title ?? (isAuthErr ? t("noAccessTitle") : "Operation Failed")}
            </h3>
            <span className="rounded border border-current/25 px-1.5 py-0.5 font-mono text-[11px]">
              {code}
            </span>
          </div>
          <p className="mt-1 text-sm">{message}</p>
          {apiErr?.retryAfterSeconds ? (
            <p className="mt-1 text-xs opacity-90">
              Retry-After: {apiErr.retryAfterSeconds}s
            </p>
          ) : null}
          {apiErr?.requestId ? (
            <p className="mt-1 font-mono text-xs opacity-80">
              Request ID: {apiErr.requestId}
            </p>
          ) : null}
          {onRetry && !isAuthErr ? (
            <div className="mt-3">
              <Button variant="outline" size="sm" onClick={onRetry}>
                <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                {t("retryAction")}
              </Button>
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}
