import { Link } from "react-router-dom";
import { Compass } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { useI18n } from "@/lib/i18n";

export function NotFoundPage() {
  const { t } = useI18n();
  return (
    <div className="flex min-h-[60vh] flex-col items-center justify-center text-center">
      <div className="mb-4 rounded-full bg-[var(--bg-elevated)] p-4 text-[var(--text-muted)]">
        <Compass className="h-8 w-8" aria-hidden="true" />
      </div>
      <h1 className="text-2xl font-bold text-[var(--text-primary)]">{t("notFoundTitle")}</h1>
      <p className="mt-2 max-w-md text-sm text-[var(--text-secondary)]">
        The requested ResearchPilot view does not exist or its URL parameters are invalid.
      </p>
      <Link to="/" className="mt-5">
        <Button>{t("backToHome")}</Button>
      </Link>
    </div>
  );
}
