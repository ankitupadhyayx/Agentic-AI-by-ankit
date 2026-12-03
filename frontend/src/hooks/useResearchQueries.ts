import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "@/lib/auth";
import { isTerminalExecutionStatus } from "@/lib/status";
import { ApiError } from "@/services/apiClient";
import { researchApi } from "@/services/researchApi";

const POLL_INTERVAL_MS = 2500;

export const queryKeys = {
  limits: ["gateway-limits"] as const,
  healthLive: ["health-live"] as const,
  healthReady: ["health-ready"] as const,
  history: (params: Record<string, unknown>, authKey: string) =>
    ["research-history", authKey, params] as const,
  reportsList: (params: Record<string, unknown>, authKey: string) =>
    ["saved-reports", authKey, params] as const,
  execution: (executionId: string, authKey: string) =>
    ["execution", executionId, authKey] as const,
  plan: (executionId: string, authKey: string) => ["plan", executionId, authKey] as const,
  events: (executionId: string, authKey: string) => ["events", executionId, authKey] as const,
  sources: (executionId: string, params: Record<string, unknown>, authKey: string) =>
    ["sources", executionId, authKey, params] as const,
  sourceDetail: (executionId: string, sourceId: string, authKey: string) =>
    ["source-detail", executionId, sourceId, authKey] as const,
  evidence: (executionId: string, params: Record<string, unknown>, authKey: string) =>
    ["evidence", executionId, authKey, params] as const,
  evidenceDetail: (executionId: string, evidenceId: string, authKey: string) =>
    ["evidence-detail", executionId, evidenceId, authKey] as const,
  claims: (executionId: string, params: Record<string, unknown>, authKey: string) =>
    ["claims", executionId, authKey, params] as const,
  conflicts: (executionId: string, params: Record<string, unknown>, authKey: string) =>
    ["conflicts", executionId, authKey, params] as const,
  executionReport: (executionId: string, authKey: string) =>
    ["execution-report", executionId, authKey] as const,
  reportById: (reportId: string, authKey: string) =>
    ["report-by-id", reportId, authKey] as const,
  systemMetrics: (diagKey: string) => ["system-metrics", diagKey] as const,
  systemDiagnostics: (diagKey: string) => ["system-diagnostics", diagKey] as const,
};

function useAuthScopeKey(): string {
  const { auth } = useAuth();
  if (auth.mode === "bearer_token") {
    return `bearer:${auth.bearerSubject}:${auth.bearerRole}`;
  }
  if (auth.mode === "session_token") {
    return `session:${auth.sessionToken.slice(0, 8)}`;
  }
  return "anon";
}

export function useGatewayLimitsQuery() {
  return useQuery({
    queryKey: queryKeys.limits,
    queryFn: ({ signal }) => researchApi.getGatewayLimits(signal),
    staleTime: 60_000,
  });
}

export function useReadyHealthQuery() {
  return useQuery({
    queryKey: queryKeys.healthReady,
    queryFn: ({ signal }) => researchApi.getReadyHealth(signal),
    refetchInterval: 30_000,
    retry: false,
  });
}

export function useResearchHistoryQuery(params: {
  q?: string;
  status?: string;
  sort_by?: string;
  sort_order?: "asc" | "desc";
  date_from?: string;
  date_to?: string;
  limit?: number;
  offset?: number;
}) {
  const { getAuthHeaders } = useAuth();
  const authKey = useAuthScopeKey();
  return useQuery({
    queryKey: queryKeys.history(params, authKey),
    queryFn: ({ signal }) => researchApi.listHistory(params, getAuthHeaders(), signal),
    placeholderData: (prev) => prev,
  });
}

export function useSavedReportsQuery(params: {
  q?: string;
  status?: string;
  sort_by?: string;
  sort_order?: "asc" | "desc";
  limit?: number;
  offset?: number;
}) {
  const { getAuthHeaders } = useAuth();
  const authKey = useAuthScopeKey();
  return useQuery({
    queryKey: queryKeys.reportsList(params, authKey),
    queryFn: ({ signal }) => researchApi.listSavedReports(params, getAuthHeaders(), signal),
    placeholderData: (prev) => prev,
  });
}

export function useExecutionStatusQuery(executionId: string) {
  const { getAuthHeaders } = useAuth();
  const authKey = useAuthScopeKey();
  return useQuery({
    queryKey: queryKeys.execution(executionId, authKey),
    queryFn: ({ signal }) => researchApi.getExecutionStatus(executionId, getAuthHeaders(), signal),
    enabled: Boolean(executionId),
    refetchInterval: (query) => {
      if (query.state.error instanceof ApiError && [401, 403, 404].includes(query.state.error.status)) {
        return false;
      }
      const status = query.state.data?.status;
      return isTerminalExecutionStatus(status) ? false : POLL_INTERVAL_MS;
    },
  });
}

export function useExecutionPlanQuery(executionId: string, shouldPoll: boolean) {
  const { getAuthHeaders } = useAuth();
  const authKey = useAuthScopeKey();
  return useQuery({
    queryKey: queryKeys.plan(executionId, authKey),
    queryFn: ({ signal }) => researchApi.getExecutionPlan(executionId, getAuthHeaders(), signal),
    enabled: Boolean(executionId),
    retry: (count, error) => !(error instanceof ApiError && error.status === 404) && count < 1,
    refetchInterval: (query) => {
      if (!shouldPoll) {
        return false;
      }
      if (query.state.error instanceof ApiError && [401, 403].includes(query.state.error.status)) {
        return false;
      }
      return POLL_INTERVAL_MS;
    },
  });
}

export function useExecutionEventsQuery(executionId: string, shouldPoll: boolean) {
  const { getAuthHeaders } = useAuth();
  const authKey = useAuthScopeKey();
  return useQuery({
    queryKey: queryKeys.events(executionId, authKey),
    queryFn: ({ signal }) =>
      researchApi.getExecutionEvents(executionId, { limit: 200, offset: 0 }, getAuthHeaders(), signal),
    enabled: Boolean(executionId),
    refetchInterval: shouldPoll ? POLL_INTERVAL_MS : false,
  });
}

export function useExecutionSourcesQuery(
  executionId: string,
  params: {
    domain?: string;
    extraction_status?: string;
    min_relevance?: number;
    sort_by?: string;
    sort_order?: "asc" | "desc";
    limit?: number;
    offset?: number;
  },
  shouldPoll = false,
) {
  const { getAuthHeaders } = useAuth();
  const authKey = useAuthScopeKey();
  return useQuery({
    queryKey: queryKeys.sources(executionId, params, authKey),
    queryFn: ({ signal }) => researchApi.listSources(executionId, params, getAuthHeaders(), signal),
    enabled: Boolean(executionId),
    refetchInterval: shouldPoll ? 4000 : false,
  });
}

export function useExecutionEvidenceQuery(
  executionId: string,
  params: {
    verification_status?: string;
    source_id?: string;
    evidence_type?: string;
    limit?: number;
    offset?: number;
  },
  shouldPoll = false,
) {
  const { getAuthHeaders } = useAuth();
  const authKey = useAuthScopeKey();
  return useQuery({
    queryKey: queryKeys.evidence(executionId, params, authKey),
    queryFn: ({ signal }) =>
      researchApi.listEvidence(executionId, params, getAuthHeaders(), signal),
    enabled: Boolean(executionId),
    refetchInterval: shouldPoll ? 4000 : false,
  });
}

export function useExecutionClaimsQuery(
  executionId: string,
  params: { support_status?: string; importance?: string; limit?: number; offset?: number },
) {
  const { getAuthHeaders } = useAuth();
  const authKey = useAuthScopeKey();
  return useQuery({
    queryKey: queryKeys.claims(executionId, params, authKey),
    queryFn: ({ signal }) => researchApi.listClaims(executionId, params, getAuthHeaders(), signal),
    enabled: Boolean(executionId),
  });
}

export function useExecutionConflictsQuery(
  executionId: string,
  params: {
    conflict_category?: string;
    severity?: string;
    resolution_status?: string;
    limit?: number;
    offset?: number;
  },
) {
  const { getAuthHeaders } = useAuth();
  const authKey = useAuthScopeKey();
  return useQuery({
    queryKey: queryKeys.conflicts(executionId, params, authKey),
    queryFn: ({ signal }) =>
      researchApi.listConflicts(executionId, params, getAuthHeaders(), signal),
    enabled: Boolean(executionId),
  });
}

export function useExecutionReportQuery(executionId: string, enabled = true) {
  const { getAuthHeaders } = useAuth();
  const authKey = useAuthScopeKey();
  return useQuery({
    queryKey: queryKeys.executionReport(executionId, authKey),
    queryFn: ({ signal }) => researchApi.getExecutionReport(executionId, getAuthHeaders(), signal),
    enabled: Boolean(executionId) && enabled,
    retry: (count, error) => !(error instanceof ApiError && [401, 403, 404].includes(error.status)) && count < 1,
  });
}

export function useReportByIdQuery(reportId: string) {
  const { getAuthHeaders } = useAuth();
  const authKey = useAuthScopeKey();
  return useQuery({
    queryKey: queryKeys.reportById(reportId, authKey),
    queryFn: ({ signal }) => researchApi.getReportById(reportId, getAuthHeaders(), signal),
    enabled: Boolean(reportId),
    retry: (count, error) => !(error instanceof ApiError && [401, 403, 404].includes(error.status)) && count < 1,
  });
}

export function useCancelExecutionMutation(executionId: string) {
  const queryClient = useQueryClient();
  const { getAuthHeaders } = useAuth();
  const authKey = useAuthScopeKey();
  return useMutation({
    mutationFn: (reason?: string) =>
      researchApi.cancelExecution(executionId, reason, getAuthHeaders()),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.execution(executionId, authKey) });
      void queryClient.invalidateQueries({ queryKey: queryKeys.events(executionId, authKey) });
      void queryClient.invalidateQueries({ queryKey: queryKeys.plan(executionId, authKey) });
    },
  });
}

export function useGenerateReportMutation(executionId: string) {
  const queryClient = useQueryClient();
  const { getAuthHeaders } = useAuth();
  const authKey = useAuthScopeKey();
  return useMutation({
    mutationFn: ({
      regenerate,
      idempotencyKey,
    }: {
      regenerate: boolean;
      idempotencyKey?: string;
    }) => researchApi.generateReport(executionId, regenerate, getAuthHeaders(), idempotencyKey),
    onSuccess: (data) => {
      queryClient.setQueryData(queryKeys.executionReport(executionId, authKey), data);
      void queryClient.invalidateQueries({ queryKey: ["saved-reports"] });
    },
  });
}
