import { useState, type ReactNode } from "react";
import { Link, NavLink, useLocation, useParams } from "react-router-dom";
import {
  Activity,
  ChevronLeft,
  ChevronRight,
  Compass,
  FileText,
  History,
  Home,
  Menu,
  ServerCog,
  Settings as SettingsIcon,
  ShieldCheck,
  X,
} from "lucide-react";
import { LanguageSwitcher, ThemeSwitcher } from "@/components/layout/ThemeLanguageControls";
import { useAuth } from "@/lib/auth";
import { cn } from "@/lib/cn";
import { useI18n } from "@/lib/i18n";

export function AppShell({ children }: { children: ReactNode }) {
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const { executionId } = useParams<{ executionId?: string }>();
  const location = useLocation();
  const { auth } = useAuth();
  const { t, locale } = useI18n();

  const navItems = [
    { to: "/", label: t("navHome"), icon: Home, end: true },
    { to: "/history", label: t("navHistory"), icon: History, end: false },
    { to: "/reports", label: t("navReports"), icon: FileText, end: false },
    { to: "/health", label: t("navHealth"), icon: ServerCog, end: false },
    { to: "/settings", label: t("navSettings"), icon: SettingsIcon, end: false },
  ];

  const authLabel =
    auth.mode === "bearer_token"
      ? `${t("sessionBadgeBearer")}: ${auth.bearerSubject}`
      : auth.mode === "session_token"
        ? t("sessionBadgeUser")
        : t("sessionBadgeAnon");

  const routeBreadcrumb = (() => {
    if (location.pathname === "/") return t("navHome");
    if (location.pathname.startsWith("/history")) return t("navHistory");
    if (location.pathname.startsWith("/reports")) return t("navReports");
    if (location.pathname.startsWith("/health")) return t("navHealth");
    if (location.pathname.startsWith("/settings")) return t("navSettings");
    if (executionId) {
      if (location.pathname.endsWith("/results")) {
        return locale === "hi" ? "कार्यक्षेत्र / परिणाम" : "Workspace / Results";
      }
      if (location.pathname.endsWith("/report")) {
        return locale === "hi" ? "कार्यक्षेत्र / रिपोर्ट" : "Workspace / Report";
      }
      if (location.pathname.endsWith("/sources")) {
        return locale === "hi" ? "कार्यक्षेत्र / स्रोत" : "Workspace / Sources";
      }
      if (location.pathname.endsWith("/evidence")) {
        return locale === "hi" ? "कार्यक्षेत्र / साक्ष्य" : "Workspace / Evidence";
      }
      if (location.pathname.endsWith("/claims")) {
        return locale === "hi" ? "कार्यक्षेत्र / दावे" : "Workspace / Claims & Conflicts";
      }
      return t("navWorkspace");
    }
    return t("brandName");
  })();

  const SidebarNav = ({ isMobile = false }: { isMobile?: boolean }) => (
    <div className="flex h-full flex-col">
      <div className="flex h-16 items-center justify-between border-b border-[var(--border-subtle)] px-4">
        <Link
          to="/"
          onClick={() => setMobileOpen(false)}
          className="flex items-center gap-2.5 text-[var(--text-primary)] no-underline"
        >
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-[var(--accent)] text-white shadow-xs">
            <Compass className="h-4.5 w-4.5" aria-hidden="true" />
          </span>
          {(!collapsed || isMobile) && (
            <span className="min-w-0">
              <span className="block truncate text-sm font-bold tracking-tight">
                {t("brandName")}
              </span>
              <span className="block truncate text-[11px] text-[var(--text-muted)]">
                {t("brandTagline")}
              </span>
            </span>
          )}
        </Link>
        {isMobile ? (
          <button
            type="button"
            onClick={() => setMobileOpen(false)}
            aria-label="Close navigation menu"
            className="rounded-lg p-1.5 text-[var(--text-muted)] hover:bg-[var(--bg-elevated)]"
          >
            <X className="h-5 w-5" aria-hidden="true" />
          </button>
        ) : (
          <button
            type="button"
            onClick={() => setCollapsed((prev) => !prev)}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            aria-expanded={!collapsed}
            className="hidden rounded-lg p-1.5 text-[var(--text-muted)] hover:bg-[var(--bg-elevated)] lg:inline-flex cursor-pointer"
          >
            {collapsed ? (
              <ChevronRight className="h-4 w-4" aria-hidden="true" />
            ) : (
              <ChevronLeft className="h-4 w-4" aria-hidden="true" />
            )}
          </button>
        )}
      </div>

      <nav aria-label="Primary navigation" className="flex-1 space-y-1 p-3">
        {navItems.map((item) => {
          const Icon = item.icon;
          return (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              onClick={() => setMobileOpen(false)}
              title={collapsed && !isMobile ? item.label : undefined}
              className={({ isActive }) =>
                cn(
                  "flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-colors",
                  isActive
                    ? "bg-[var(--accent-soft)] text-[var(--accent-text)]"
                    : "text-[var(--text-secondary)] hover:bg-[var(--bg-elevated)] hover:text-[var(--text-primary)]",
                  collapsed && !isMobile && "justify-center px-2",
                )
              }
            >
              <Icon className="h-4.5 w-4.5 shrink-0" aria-hidden="true" />
              {(!collapsed || isMobile) && <span className="truncate">{item.label}</span>}
            </NavLink>
          );
        })}

        {executionId ? (
          <div className="pt-4">
            {(!collapsed || isMobile) && (
              <p className="px-3 pb-1.5 text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                {locale === "hi" ? "सक्रिय कार्यक्षेत्र" : "Active Execution"}
              </p>
            )}
            <NavLink
              to={`/research/${executionId}`}
              end
              onClick={() => setMobileOpen(false)}
              className={({ isActive }) =>
                cn(
                  "flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors",
                  isActive
                    ? "bg-[var(--accent-soft)] text-[var(--accent-text)]"
                    : "text-[var(--text-secondary)] hover:bg-[var(--bg-elevated)]",
                  collapsed && !isMobile && "justify-center px-2",
                )
              }
            >
              <Activity className="h-4 w-4 shrink-0" aria-hidden="true" />
              {(!collapsed || isMobile) && (
                <span className="truncate font-mono text-xs">{executionId.slice(0, 8)}...</span>
              )}
            </NavLink>
          </div>
        ) : null}
      </nav>

      {(!collapsed || isMobile) && (
        <div className="border-t border-[var(--border-subtle)] p-3">
          <Link
            to="/settings"
            onClick={() => setMobileOpen(false)}
            className="flex items-center gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-3 py-2 text-xs text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
          >
            <ShieldCheck className="h-4 w-4 shrink-0 text-[var(--accent-text)]" aria-hidden="true" />
            <span className="truncate">{authLabel}</span>
          </Link>
        </div>
      )}
    </div>
  );

  return (
    <div className="flex min-h-screen bg-[var(--bg-app)] text-[var(--text-primary)]">
      <a href="#main-content" className="skip-link">
        {t("skipToContent")}
      </a>

      {/* Desktop Sidebar */}
      <aside
        className={cn(
          "no-print hidden shrink-0 border-r border-[var(--border-subtle)] bg-[var(--bg-surface)] transition-[width] duration-150 lg:block",
          collapsed ? "w-16" : "w-64",
        )}
      >
        <div className="sticky top-0 h-screen">
          <SidebarNav />
        </div>
      </aside>

      {/* Mobile Drawer */}
      {mobileOpen ? (
        <div className="no-print fixed inset-0 z-40 flex lg:hidden" role="dialog" aria-modal="true" aria-label="Navigation">
          <div
            className="fixed inset-0 bg-black/50"
            onClick={() => setMobileOpen(false)}
            aria-hidden="true"
          />
          <aside className="relative z-50 h-full w-72 max-w-[85vw] border-r border-[var(--border-subtle)] bg-[var(--bg-surface)]">
            <SidebarNav isMobile />
          </aside>
        </div>
      ) : null}

      {/* Main Content Column */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="no-print sticky top-0 z-30 flex h-16 items-center justify-between gap-3 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)]/95 px-4 backdrop-blur-xs sm:px-6">
          <div className="flex min-w-0 items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              aria-label={t("navMenuToggle")}
              aria-expanded={mobileOpen}
              className="rounded-lg border border-[var(--border-subtle)] p-2 text-[var(--text-secondary)] hover:bg-[var(--bg-elevated)] lg:hidden"
            >
              <Menu className="h-4.5 w-4.5" aria-hidden="true" />
            </button>
            <div className="min-w-0">
              <p className="truncate text-sm font-semibold text-[var(--text-primary)]">
                {routeBreadcrumb}
              </p>
              <p className="hidden text-[11px] text-[var(--text-muted)] md:block">
                Research → Workspace → Results → Report → History
              </p>
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            <LanguageSwitcher />
            <ThemeSwitcher />
          </div>
        </header>

        <main
          id="main-content"
          tabIndex={-1}
          className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 focus:outline-none sm:px-6 lg:px-8"
        >
          {children}
        </main>
      </div>
    </div>
  );
}
