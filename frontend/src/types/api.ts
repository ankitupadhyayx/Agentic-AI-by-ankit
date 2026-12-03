// Strictly mirrors ResearchPilot backend Pydantic v2 schemas (Phases 1–7).

export type IntentCategory =
  | "GREETING"
  | "RESEARCH"
  | "GENERAL_QUESTION"
  | "CLARIFICATION_REQUIRED"
  | "INVALID_INPUT"
  | "ABUSIVE_INPUT"
  | "PROMPT_INJECTION"
  | "OUT_OF_SCOPE";

export type ExecutionStatus =
  | "PENDING"
  | "PLANNING"
  | "RUNNING"
  | "VALIDATING"
  | "COMPLETED"
  | "PARTIAL"
  | "FAILED"
  | "CANCELLED"
  | (string & {});

export type TaskStatus =
  | "PENDING"
  | "READY"
  | "RUNNING"
  | "SUCCEEDED"
  | "FAILED"
  | "BLOCKED"
  | "SKIPPED"
  | "CANCELLED"
  | (string & {});

export type ReportStatus =
  | "COMPLETED"
  | "COMPLETED_WITH_LIMITATIONS"
  | "INSUFFICIENT_EVIDENCE"
  | "VALIDATION_FAILED"
  | (string & {});

export type EvidenceVerificationStatus =
  | "VERIFIED"
  | "UNVERIFIED"
  | "QUOTE_MISMATCH"
  | "SOURCE_UNAVAILABLE"
  | (string & {});

export type ClaimSupportStatus =
  | "SUPPORTED"
  | "PARTIALLY_SUPPORTED"
  | "CONTRADICTED"
  | "UNSUPPORTED"
  | "INSUFFICIENT_EVIDENCE"
  | (string & {});

export type CitationValidationStatus =
  | "VALID"
  | "INVALID_SOURCE"
  | "INVALID_EVIDENCE"
  | "QUOTE_MISMATCH"
  | "UNSUPPORTED_CLAIM"
  | "CROSS_EXECUTION_REFERENCE"
  | "INSUFFICIENT_METADATA"
  | (string & {});

export type ConflictSeverity = "LOW" | "MEDIUM" | "HIGH" | (string & {});
export type ConflictResolutionStatus =
  | "UNRESOLVED"
  | "CONTEXTUALLY_EXPLAINED"
  | "POTENTIAL_CONFLICT"
  | (string & {});

export interface ErrorDetail {
  code: string;
  message: string;
  details?: Record<string, unknown> | null;
}

export interface PaginationMeta {
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export interface ResearchRequestPayload {
  message: string;
  session_id?: string | null;
  metadata?: Record<string, unknown> | null;
}

export interface GatewayResponse {
  success: boolean;
  request_id: string;
  intent: IntentCategory | null;
  normalized_message: string | null;
  requires_clarification: boolean;
  response_message: string;
  research_allowed: boolean;
  error: ErrorDetail | null;
}

export interface GatewayLimitsResponse {
  success: boolean;
  request_id: string;
  min_input_length: number;
  max_input_length: number;
  rate_limit_requests: number;
  rate_limit_research_requests: number;
  rate_limit_report_requests: number;
  rate_limit_window_seconds: number;
  max_tasks_per_plan: number;
  max_execution_duration_seconds: number;
  gemini_enabled: boolean;
  tavily_enabled: boolean;
  auth_tokens_enabled: boolean;
}

export interface ResearchExecutionStartResponse {
  success: boolean;
  request_id: string;
  execution_id: string;
  session_id: string;
  status: ExecutionStatus;
  objective: string;
  created_at: string;
  error: ErrorDetail | null;
}

export interface ExecutionProgressSummary {
  total_tasks: number;
  completed_tasks: number;
  failed_tasks: number;
  blocked_tasks: number;
  running_tasks: number;
  pending_tasks: number;
  cancelled_tasks: number;
  completion_percentage: number;
}

export interface ResearchExecutionStatusResponse {
  success: boolean;
  request_id: string;
  execution_id: string;
  session_id: string;
  status: ExecutionStatus;
  objective: string;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  progress_summary: ExecutionProgressSummary;
  task_counts_by_status: Record<string, number>;
  current_stage?: string | null;
  recovery_attempts?: number;
  cancellation_requested?: boolean;
  duration_seconds?: number | null;
  error_code: string | null;
  error_summary: string | null;
  error: ErrorDetail | null;
}

export interface PlannedTaskItem {
  task_id: string;
  title: string;
  description: string;
  task_type: string;
  assigned_tool: string | null;
  dependencies: string[];
  expected_output: string;
  status: TaskStatus;
  attempt_count: number;
  result_json: Record<string, unknown> | null;
  error_code: string | null;
  error_summary: string | null;
  started_at: string | null;
  completed_at: string | null;
}

export interface ResearchPlanResponse {
  success: boolean;
  request_id: string;
  plan_id: string;
  execution_id: string;
  objective: string;
  summary: string | null;
  execution_strategy: string | null;
  estimated_complexity: string | null;
  validation_status: string;
  plan_version: number;
  created_at: string;
  tasks: PlannedTaskItem[];
  error: ErrorDetail | null;
}

export interface ExecutionEventItem {
  event_id: string;
  sequence_number: number;
  timestamp: string;
  event_type: string;
  task_id: string | null;
  tool_name: string | null;
  status: string;
  input_summary: string | null;
  output_summary: string | null;
  duration_ms: number | null;
  error_code: string | null;
}

export interface ResearchEventsResponse {
  success: boolean;
  request_id: string;
  execution_id: string;
  events: ExecutionEventItem[];
  pagination: PaginationMeta;
  error: ErrorDetail | null;
}

export interface CancelExecutionResponse {
  success: boolean;
  request_id: string;
  execution_id: string;
  status: ExecutionStatus;
  cancellation_requested: boolean;
  already_terminal: boolean;
  message: string;
  error: ErrorDetail | null;
}

export interface SourceScoresSummary {
  relevance_score: number;
  freshness_score: number;
  quality_score: number;
  diversity_score: number;
  final_score: number;
}

export interface ResearchSourceListItem {
  source_id: string;
  execution_id: string;
  title: string;
  url: string;
  canonical_url: string;
  final_url: string | null;
  domain: string;
  provider: string;
  snippet: string;
  published_at: string | null;
  retrieved_at: string;
  extracted_at: string | null;
  extraction_status: string;
  extraction_error_code: string | null;
  extraction_error_message: string | null;
  scores: SourceScoresSummary;
  discovered_by_queries: string[];
  has_extracted_text: boolean;
  extracted_text_length: number;
  metadata: Record<string, unknown>;
}

export interface ResearchSourceDetailItem extends ResearchSourceListItem {
  extracted_text: string | null;
  extracted_title: string | null;
  meta_description: string | null;
  author: string | null;
}

export interface ResearchSourcesListResponse {
  success: boolean;
  request_id: string;
  execution_id: string;
  sources: ResearchSourceListItem[];
  pagination: PaginationMeta;
  error: ErrorDetail | null;
}

export interface ResearchSourceDetailResponse {
  success: boolean;
  request_id: string;
  execution_id: string;
  source: ResearchSourceDetailItem;
  error: ErrorDetail | null;
}

export interface EvidenceSummaryItem {
  evidence_id: string;
  execution_id: string;
  source_id: string;
  source_url: string;
  canonical_url: string;
  source_title: string;
  domain: string;
  exact_quote: string;
  char_start: number | null;
  char_end: number | null;
  evidence_type: string;
  relevance_score: number;
  quality_score: number;
  published_at: string | null;
  retrieved_at: string;
  extracted_at: string | null;
  verification_status: EvidenceVerificationStatus;
  claim_ids: string[];
  limitations: string[];
}

export interface EvidenceDetailItem extends EvidenceSummaryItem {
  supporting_text: string;
  quote_hash: string;
  section_hint: string | null;
  created_at: string;
}

export interface ExecutionEvidenceListResponse {
  success: boolean;
  request_id: string;
  execution_id: string;
  evidence: EvidenceSummaryItem[];
  pagination: PaginationMeta;
  error: ErrorDetail | null;
}

export interface ExecutionEvidenceDetailResponse {
  success: boolean;
  request_id: string;
  execution_id: string;
  evidence: EvidenceDetailItem;
  error: ErrorDetail | null;
}

export interface ClaimEvidenceLinkItem {
  link_id: string;
  evidence_id: string;
  source_id: string;
  stance: string;
  relevance_score: number;
  rationale_summary: string;
}

export interface ClaimItem {
  claim_id: string;
  execution_id: string;
  claim_text: string;
  claim_category: string;
  importance: string;
  support_status: ClaimSupportStatus;
  confidence_score: number;
  confidence_label: string;
  conflict_status: string;
  limitations: string | null;
  evidence_links: ClaimEvidenceLinkItem[];
}

export interface ExecutionClaimsResponse {
  success: boolean;
  request_id: string;
  execution_id: string;
  claims: ClaimItem[];
  pagination: PaginationMeta;
  error: ErrorDetail | null;
}

export interface ConflictItem {
  conflict_id: string;
  execution_id: string;
  claim_ids: string[];
  side_a_evidence_ids: string[];
  side_b_evidence_ids: string[];
  conflict_category: string;
  description: string;
  severity: ConflictSeverity;
  resolution_status: ConflictResolutionStatus;
  resolution_notes: string | null;
  created_at: string;
}

export interface ExecutionConflictsResponse {
  success: boolean;
  request_id: string;
  execution_id: string;
  conflicts: ConflictItem[];
  pagination: PaginationMeta;
  error: ErrorDetail | null;
}

export interface CoverageMetricsSummary {
  total_sources: number;
  extracted_sources: number;
  failed_extraction_sources: number;
  total_evidence_passages: number;
  verified_evidence_passages: number;
  duplicate_evidence_removed: number;
  total_claims: number;
  supported_claims: number;
  partially_supported_claims: number;
  unsupported_claims: number;
  contradicted_claims: number;
  insufficient_evidence_claims: number;
  valid_citations: number;
  invalid_citations: number;
  potential_conflicts: number;
  unresolved_conflicts: number;
  evidence_coverage_pct: number;
  average_evidence_quality: number;
}

export interface ReportFinding {
  finding_id: string;
  statement: string;
  claim_ids: string[];
  evidence_ids: string[];
  citation_source_ids: string[];
  support_status: ClaimSupportStatus;
  confidence_label: "HIGH" | "MEDIUM" | "LOW" | "INSUFFICIENT";
}

export interface ReportAnalysisSection {
  section_id: string;
  heading: string;
  content: string;
  claim_ids: string[];
  evidence_ids: string[];
  citation_source_ids: string[];
  is_interpretation: boolean;
}

export interface ReportComparisonTable {
  caption: string;
  columns: string[];
  rows: string[][];
  evidence_ids: string[];
}

export interface ReportConflictEntry {
  conflict_id: string;
  summary: string;
  conflict_category: string;
  severity: ConflictSeverity;
  resolution_status: ConflictResolutionStatus;
  side_a_evidence_ids: string[];
  side_b_evidence_ids: string[];
  context_notes: string | null;
}

export interface ReportReference {
  ref_number: number;
  source_id: string;
  title: string;
  url: string;
  canonical_url: string;
  domain: string;
  published_at: string | null;
  retrieved_at: string;
  evidence_ids: string[];
}

export interface ResearchReportSchema {
  report_id: string;
  execution_id: string;
  research_goal: string;
  title: string;
  generated_at: string;
  status: ReportStatus;
  provider: string;
  model: string | null;
  validation_passed: boolean;
  validation_errors: string[];
  repair_attempts: number;
  executive_summary: string;
  research_objectives: string[];
  research_methodology: string;
  key_findings: ReportFinding[];
  detailed_analysis: ReportAnalysisSection[];
  comparison_table: ReportComparisonTable | null;
  conflicting_information: ReportConflictEntry[];
  evidence_limitations: string[];
  conclusion: string;
  further_research_suggestions: string[];
  references: ReportReference[];
  quality_summary: CoverageMetricsSummary;
  markdown_content: string;
}

export interface ReportCitationItem {
  citation_id: string;
  source_id: string | null;
  evidence_id: string | null;
  claim_id: string | null;
  target_type: string;
  citation_key: string;
  validation_status: CitationValidationStatus;
  valid: boolean;
  message: string;
  created_at: string;
}

export interface ReportCitationSummary {
  total_checked: number;
  valid_count: number;
  invalid_count: number;
  all_valid: boolean;
}

export interface ResearchReportEnvelopeResponse {
  success: boolean;
  request_id: string;
  execution_id: string;
  report_id: string;
  created: boolean;
  report: ResearchReportSchema;
  citation_summary: ReportCitationSummary;
  citations: ReportCitationItem[];
  error: ErrorDetail | null;
}

export interface ResearchHistoryItem {
  execution_id: string;
  session_id: string;
  objective: string;
  status: ExecutionStatus;
  current_stage: string | null;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  duration_seconds: number | null;
  source_count: number;
  evidence_count: number;
  has_report: boolean;
  report_id: string | null;
  recovery_attempts: number;
  error_code: string | null;
}

export interface ResearchHistorySummary {
  total: number;
  completed: number;
  partial: number;
  failed: number;
  cancelled: number;
  active: number;
}

export interface ResearchHistoryResponse {
  success: boolean;
  request_id: string;
  executions: ResearchHistoryItem[];
  summary: ResearchHistorySummary;
  pagination: PaginationMeta;
  error: ErrorDetail | null;
}

export interface SavedReportSummaryItem {
  report_id: string;
  execution_id: string;
  title: string;
  research_goal: string;
  status: ReportStatus;
  validation_passed: boolean;
  generated_at: string;
  provider: string;
  model: string | null;
  quality_summary: CoverageMetricsSummary;
  citation_valid_count: number;
  citation_invalid_count: number;
}

export interface SavedReportsListResponse {
  success: boolean;
  request_id: string;
  reports: SavedReportSummaryItem[];
  pagination: PaginationMeta;
  error: ErrorDetail | null;
}

export interface IssueTokenResponse {
  success: boolean;
  request_id: string;
  token: string;
  token_type: string;
  subject: string;
  role: string;
  expires_at: string;
  error: ErrorDetail | null;
}

export interface LiveHealthResponse {
  success: boolean;
  status: string;
  draining: boolean;
  request_id: string;
}

export interface DependencyCheckResult {
  status: string;
  required: boolean;
  details: Record<string, unknown>;
}

export interface ReadyHealthResponse {
  success: boolean;
  status: string;
  request_id: string;
  draining: boolean;
  dependencies: Record<string, DependencyCheckResult>;
  error: ErrorDetail | null;
}

export interface MetricsSnapshot {
  total_classifications: number;
  gemini_calls: number;
  fast_path_classifications: number;
  provider_errors: number;
  total_latency_ms: number;
  average_latency_ms: number;
  total_retries: number;
  low_confidence_classifications: number;
  evidence_passages_collected: number;
  evidence_duplicates_removed: number;
  evidence_collection_total_ms: number;
  claims_extracted: number;
  claims_mapped: number;
  unsupported_claims: number;
  citation_validation_failures: number;
  potential_conflicts_detected: number;
  unresolved_conflicts: number;
  reports_generated: number;
  report_validation_failures: number;
  report_synthesis_total_ms: number;
  report_repair_retries: number;
  http_requests_total: number;
  http_requests_by_status_group: Record<string, number>;
  http_request_total_ms: number;
  rate_limit_exceeded_total: number;
  rate_limit_exceeded_by_bucket: Record<string, number>;
  executions_completed: number;
  executions_partial: number;
  executions_failed: number;
  executions_cancelled: number;
  executions_resumed: number;
  execution_total_duration_ms: number;
  recovery_outcomes: Record<string, number>;
  idempotency_replays: number;
  idempotency_conflicts: number;
  tool_calls_total: number;
  tool_calls_failed: number;
  tool_calls_by_name: Record<string, number>;
  search_failures: number;
  extraction_failures: number;
  llm_calls_total: number;
  llm_prompt_tokens: number;
  llm_completion_tokens: number;
  llm_total_tokens: number;
}

export interface SystemMetricsResponse {
  success: boolean;
  request_id: string;
  metrics: MetricsSnapshot;
  database_pool: Record<string, unknown>;
  active_executions: number;
  draining: boolean;
  error: ErrorDetail | null;
}

export interface TraceSpanSummary {
  trace_id: string;
  span_id: string;
  parent_span_id: string | null;
  name: string;
  status: string;
  duration_ms: number | null;
  attributes: Record<string, unknown>;
}

export interface SystemDiagnosticsResponse {
  success: boolean;
  request_id: string;
  authenticated_as: string;
  environment: string;
  database_backend: string;
  database_pool: Record<string, unknown>;
  worker_id: string;
  draining: boolean;
  active_executions: number;
  active_execution_ids: string[];
  providers: Record<string, unknown>;
  recovery_policy: Record<string, unknown>;
  recent_spans: TraceSpanSummary[];
  error: ErrorDetail | null;
}
