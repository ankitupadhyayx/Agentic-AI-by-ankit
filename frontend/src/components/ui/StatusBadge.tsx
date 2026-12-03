import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Info,
  XCircle,
} from "lucide-react";
import { cn } from "@/lib/cn";
import { useI18n } from "@/lib/i18n";
import { getStatusPresentation, type StatusTone } from "@/lib/status";

const TONE_CLASSES: Record<StatusTone, string> = {
  neutral:
    "bg-[var(--bg-elevated)] text-[var(--text-secondary)] border-[var(--border-subtle)]",
  info:
    "bg-[var(--status-info-bg)] text-[var(--status-info-fg)] border-[var(--status-info-border)]",
  success:
    "bg-[var(--status-success-bg)] text-[var(--status-success-fg)] border-[var(--status-success-border)]",
  warning:
    "bg-[var(--status-warn-bg)] text-[var(--status-warn-fg)] border-[var(--status-warn-border)]",
  error:
    "bg-[var(--status-error-bg)] text-[var(--status-error-fg)] border-[var(--status-error-border)]",
};

function ToneIcon({ tone }: { tone: StatusTone }) {
  switch (tone) {
    case "success":
      return <CheckCircle2 className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />;
    case "warning":
      return <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />;
    case "error":
      return <XCircle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />;
    case "info":
      return <Info className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />;
    default:
      return <Clock className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />;
  }
}

export function StatusBadge({
  status,
  className,
}: {
  status: string | null | undefined;
  className?: string;
}) {
  const { locale } = useI18n();
  const { label, tone } = getStatusPresentation(status, locale);
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium whitespace-nowrap",
        TONE_CLASSES[tone],
        className,
      )}
    >
      <ToneIcon tone={tone} />
      <span>{label}</span>
    </span>
  );
}
