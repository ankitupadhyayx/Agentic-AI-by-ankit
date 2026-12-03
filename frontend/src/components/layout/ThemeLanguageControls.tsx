import { Clock, Globe, Moon, Sun } from "lucide-react";
import { cn } from "@/lib/cn";
import { useI18n } from "@/lib/i18n";
import { useTheme, type ThemeMode } from "@/lib/theme";

export function ThemeSwitcher({ compact = false }: { compact?: boolean }) {
  const { mode, resolvedTheme, setMode } = useTheme();
  const { t } = useI18n();

  const options: Array<{ value: ThemeMode; label: string; shortLabel: string; icon: typeof Sun }> = [
    { value: "light", label: t("themeSun"), shortLabel: "Sun", icon: Sun },
    { value: "dark", label: t("themeMoon"), shortLabel: "Moon", icon: Moon },
    { value: "auto", label: t("themeAuto"), shortLabel: "Auto", icon: Clock },
  ];

  return (
    <div
      role="group"
      aria-label={t("themeLabel")}
      title={`${t("themeLabel")}: ${resolvedTheme === "light" ? t("themeSun") : t("themeMoon")}`}
      className="inline-flex items-center rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-0.5"
    >
      {options.map((opt) => {
        const Icon = opt.icon;
        const active = mode === opt.value;
        return (
          <button
            key={opt.value}
            type="button"
            onClick={() => setMode(opt.value)}
            aria-pressed={active}
            aria-label={opt.label}
            title={opt.label}
            className={cn(
              "inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium transition-colors cursor-pointer",
              active
                ? "bg-[var(--bg-surface)] text-[var(--accent-text)] shadow-xs"
                : "text-[var(--text-muted)] hover:text-[var(--text-primary)]",
            )}
          >
            <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            {!compact ? <span className="hidden sm:inline">{opt.shortLabel}</span> : null}
          </button>
        );
      })}
    </div>
  );
}

export function LanguageSwitcher() {
  const { locale, setLocale, t } = useI18n();
  return (
    <div
      role="group"
      aria-label={t("languageLabel")}
      className="inline-flex items-center rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-0.5"
    >
      <span className="px-1.5 text-[var(--text-muted)]" aria-hidden="true">
        <Globe className="h-3.5 w-3.5" />
      </span>
      <button
        type="button"
        onClick={() => setLocale("en")}
        aria-pressed={locale === "en"}
        aria-label="Switch language to English"
        className={cn(
          "rounded-md px-2 py-1 text-xs font-medium transition-colors cursor-pointer",
          locale === "en"
            ? "bg-[var(--bg-surface)] text-[var(--accent-text)] shadow-xs"
            : "text-[var(--text-muted)] hover:text-[var(--text-primary)]",
        )}
      >
        EN
      </button>
      <button
        type="button"
        onClick={() => setLocale("hi")}
        aria-pressed={locale === "hi"}
        aria-label="भाषा हिन्दी में बदलें"
        className={cn(
          "rounded-md px-2 py-1 text-xs font-medium transition-colors cursor-pointer",
          locale === "hi"
            ? "bg-[var(--bg-surface)] text-[var(--accent-text)] shadow-xs"
            : "text-[var(--text-muted)] hover:text-[var(--text-primary)]",
        )}
      >
        हिन्दी
      </button>
    </div>
  );
}
