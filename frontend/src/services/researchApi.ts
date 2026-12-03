import { apiRequest } from "@/services/apiClient";
import type {
  CancelExecutionResponse,
  ExecutionClaimsResponse,
  ExecutionConflictsResponse,
  ExecutionEvidenceDetailResponse,
  ExecutionEvidenceListResponse,
  GatewayLimitsResponse,
  GatewayResponse,
  IssueTokenResponse,
  LiveHealthResponse,
  ReadyHealthResponse,
  ResearchEventsResponse,
  ResearchExecutionStartResponse,
  ResearchExecutionStatusResponse,
  ResearchHistoryResponse,
  ResearchPlanResponse,
  ResearchRequestPayload,
  ResearchReportEnvelopeResponse,
  ResearchSourceDetailResponse,
  ResearchSourcesListResponse,
  SavedReportsListResponse,
  SystemDiagnosticsResponse,
  SystemMetricsResponse,
} from "@/types/api";

function buildQuery(params: Record<string, string | number | undefined | null>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "") {
      sp.set(k, String(v));
    }
  }
  const qs = sp.toString();
  return qs ? `?${qs}` : "";
}

export const researchApi = {
  getGatewayLimits(signal?: AbortSignal) {
    return apiRequest<GatewayLimitsResponse>("/gateway/limits", { signal });
  },

  validateGatewayInput(payload: ResearchRequestPayload, headers: Record<string, string>) {
    return apiRequest<GatewayResponse>("/gateway/validate", {
      method: "POST",
      body: payload,
      headers,
    });
  },

  startResearch(
    payload: ResearchRequestPayload,
    headers: Record<string, string>,
    idempotencyKey?: string,
  ) {
    return apiRequest<ResearchExecutionStartResponse>("/research", {
      method: "POST",
      body: payload,
      headers,
      idempotencyKey,
    });
  },

  listHistory(
    params: {
      q?: string;
      status?: string;
      sort_by?: string;
      sort_order?: "asc" | "desc";
      date_from?: string;
      date_to?: string;
      limit?: number;
      offset?: number;
    },
    headers: Record<string, string>,
    signal?: AbortSignal,
  ) {
    return apiRequest<ResearchHistoryResponse>(`/research${buildQuery(params)}`, {
      headers,
      signal,
    });
  },

  getExecutionStatus(
    executionId: string,
    headers: Record<string, string>,
    signal?: AbortSignal,
  ) {
    return apiRequest<ResearchExecutionStatusResponse>(`/research/${executionId}`, {
      headers,
      signal,
    });
  },

  getExecutionPlan(
    executionId: string,
    headers: Record<string, string>,
    signal?: AbortSignal,
  ) {
    return apiRequest<ResearchPlanResponse>(`/research/${executionId}/plan`, {
      headers,
      signal,
    });
  },

  getExecutionEvents(
    executionId: string,
    params: { limit?: number; offset?: number },
    headers: Record<string, string>,
    signal?: AbortSignal,
  ) {
    return apiRequest<ResearchEventsResponse>(
      `/research/${executionId}/events${buildQuery(params)}`,
      { headers, signal },
    );
  },

  cancelExecution(
    executionId: string,
    reason: string | undefined,
    headers: Record<string, string>,
  ) {
    return apiRequest<CancelExecutionResponse>(`/research/${executionId}/cancel`, {
      method: "POST",
      body: reason ? { reason } : undefined,
      headers,
    });
  },

  listSources(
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
    headers: Record<string, string>,
    signal?: AbortSignal,
  ) {
    return apiRequest<ResearchSourcesListResponse>(
      `/research/${executionId}/sources${buildQuery(params)}`,
      { headers, signal },
    );
  },

  getSourceDetail(
    executionId: string,
    sourceId: string,
    headers: Record<string, string>,
    signal?: AbortSignal,
  ) {
    return apiRequest<ResearchSourceDetailResponse>(
      `/research/${executionId}/sources/${sourceId}`,
      { headers, signal },
    );
  },

  listEvidence(
    executionId: string,
    params: {
      verification_status?: string;
      source_id?: string;
      evidence_type?: string;
      limit?: number;
      offset?: number;
    },
    headers: Record<string, string>,
    signal?: AbortSignal,
  ) {
    return apiRequest<ExecutionEvidenceListResponse>(
      `/research/${executionId}/evidence${buildQuery(params)}`,
      { headers, signal },
    );
  },

  getEvidenceDetail(
    executionId: string,
    evidenceId: string,
    headers: Record<string, string>,
    signal?: AbortSignal,
  ) {
    return apiRequest<ExecutionEvidenceDetailResponse>(
      `/research/${executionId}/evidence/${evidenceId}`,
      { headers, signal },
    );
  },

  listClaims(
    executionId: string,
    params: {
      support_status?: string;
      importance?: string;
      limit?: number;
      offset?: number;
    },
    headers: Record<string, string>,
    signal?: AbortSignal,
  ) {
    return apiRequest<ExecutionClaimsResponse>(
      `/research/${executionId}/claims${buildQuery(params)}`,
      { headers, signal },
    );
  },

  listConflicts(
    executionId: string,
    params: {
      conflict_category?: string;
      severity?: string;
      resolution_status?: string;
      limit?: number;
      offset?: number;
    },
    headers: Record<string, string>,
    signal?: AbortSignal,
  ) {
    return apiRequest<ExecutionConflictsResponse>(
      `/research/${executionId}/conflicts${buildQuery(params)}`,
      { headers, signal },
    );
  },

  generateReport(
    executionId: string,
    regenerate: boolean,
    headers: Record<string, string>,
    idempotencyKey?: string,
  ) {
    return apiRequest<ResearchReportEnvelopeResponse>(`/research/${executionId}/report`, {
      method: "POST",
      body: { regenerate },
      headers,
      idempotencyKey,
      timeoutMs: 60_000,
    });
  },

  getExecutionReport(
    executionId: string,
    headers: Record<string, string>,
    signal?: AbortSignal,
  ) {
    return apiRequest<ResearchReportEnvelopeResponse>(`/research/${executionId}/report`, {
      headers,
      signal,
    });
  },

  listSavedReports(
    params: {
      q?: string;
      status?: string;
      sort_by?: string;
      sort_order?: "asc" | "desc";
      limit?: number;
      offset?: number;
    },
    headers: Record<string, string>,
    signal?: AbortSignal,
  ) {
    return apiRequest<SavedReportsListResponse>(`/reports${buildQuery(params)}`, {
      headers,
      signal,
    });
  },

  getReportById(
    reportId: string,
    headers: Record<string, string>,
    signal?: AbortSignal,
  ) {
    return apiRequest<ResearchReportEnvelopeResponse>(`/reports/${reportId}`, {
      headers,
      signal,
    });
  },

  issueSessionToken(
    payload: { subject: string; role: "user" | "operator" },
    apiKey?: string,
  ) {
    return apiRequest<IssueTokenResponse>("/auth/token", {
      method: "POST",
      body: payload,
      headers: apiKey ? { "X-API-Key": apiKey } : {},
    });
  },

  getLiveHealth(signal?: AbortSignal) {
    return apiRequest<LiveHealthResponse>("/health/live", { signal });
  },

  getReadyHealth(signal?: AbortSignal) {
    return apiRequest<ReadyHealthResponse>("/health/ready", { signal });
  },

  getSystemMetrics(headers: Record<string, string>, signal?: AbortSignal) {
    return apiRequest<SystemMetricsResponse>("/system/metrics", { headers, signal });
  },

  getSystemDiagnostics(headers: Record<string, string>, signal?: AbortSignal) {
    return apiRequest<SystemDiagnosticsResponse>("/system/diagnostics", { headers, signal });
  },
};
