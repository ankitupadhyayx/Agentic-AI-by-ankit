import { lazy, Suspense } from "react";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AppShell } from "@/components/layout/AppShell";
import { ErrorBoundary } from "@/components/ui/ErrorBoundary";
import { NotFoundPage } from "@/components/ui/NotFoundPage";
import { LoadingSkeleton } from "@/components/ui/StateViews";
import { ToastProvider } from "@/components/ui/ToastProvider";
import { AuthProvider } from "@/lib/auth";
import { I18nProvider } from "@/lib/i18n";
import { ThemeProvider } from "@/lib/theme";
import { ResearchHomePage } from "@/features/research/ResearchHomePage";

// Route-level code splitting for heavier screens
const ResearchWorkspacePage = lazy(() =>
  import("@/features/workspace/ResearchWorkspacePage").then((m) => ({
    default: m.ResearchWorkspacePage,
  })),
);
const ResearchResultsPage = lazy(() =>
  import("@/features/workspace/ResearchResultsPage").then((m) => ({
    default: m.ResearchResultsPage,
  })),
);
const ReportViewerPage = lazy(() =>
  import("@/features/reports/ReportViewerPage").then((m) => ({
    default: m.ReportViewerPage,
  })),
);
const SourceExplorerPage = lazy(() =>
  import("@/features/sources/SourceExplorerPage").then((m) => ({
    default: m.SourceExplorerPage,
  })),
);
const EvidenceExplorerPage = lazy(() =>
  import("@/features/evidence/EvidenceExplorerPage").then((m) => ({
    default: m.EvidenceExplorerPage,
  })),
);
const ClaimsConflictsPage = lazy(() =>
  import("@/features/claims/ClaimsConflictsPage").then((m) => ({
    default: m.ClaimsConflictsPage,
  })),
);
const ResearchHistoryPage = lazy(() =>
  import("@/features/history/ResearchHistoryPage").then((m) => ({
    default: m.ResearchHistoryPage,
  })),
);
const SavedReportsPage = lazy(() =>
  import("@/features/reports/SavedReportsPage").then((m) => ({
    default: m.SavedReportsPage,
  })),
);
const SettingsPage = lazy(() =>
  import("@/features/settings/SettingsPage").then((m) => ({
    default: m.SettingsPage,
  })),
);
const SystemHealthPage = lazy(() =>
  import("@/features/health/SystemHealthPage").then((m) => ({
    default: m.SystemHealthPage,
  })),
);

export function createAppQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 10_000,
        retry: 1,
        refetchOnWindowFocus: false,
      },
    },
  });
}

const defaultQueryClient = createAppQueryClient();

export function AppRoutes() {
  return (
    <AppShell>
      <ErrorBoundary>
        <Suspense fallback={<LoadingSkeleton rows={5} />}>
          <Routes>
            <Route path="/" element={<ResearchHomePage />} />
            <Route path="/research/:executionId" element={<ResearchWorkspacePage />} />
            <Route path="/research/:executionId/results" element={<ResearchResultsPage />} />
            <Route path="/research/:executionId/report" element={<ReportViewerPage />} />
            <Route path="/research/:executionId/sources" element={<SourceExplorerPage />} />
            <Route path="/research/:executionId/evidence" element={<EvidenceExplorerPage />} />
            <Route path="/research/:executionId/claims" element={<ClaimsConflictsPage />} />
            <Route path="/history" element={<ResearchHistoryPage />} />
            <Route path="/reports" element={<SavedReportsPage />} />
            <Route path="/reports/:reportId" element={<ReportViewerPage />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="/health" element={<SystemHealthPage />} />
            <Route path="*" element={<NotFoundPage />} />
          </Routes>
        </Suspense>
      </ErrorBoundary>
    </AppShell>
  );
}

export function App({ queryClient = defaultQueryClient }: { queryClient?: QueryClient }) {
  return (
    <ThemeProvider>
      <I18nProvider>
        <AuthProvider>
          <QueryClientProvider client={queryClient}>
            <ToastProvider>
              <BrowserRouter>
                <AppRoutes />
              </BrowserRouter>
            </ToastProvider>
          </QueryClientProvider>
        </AuthProvider>
      </I18nProvider>
    </ThemeProvider>
  );
}

export default App;
