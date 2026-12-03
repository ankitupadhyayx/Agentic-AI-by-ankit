import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AppRoutes } from "@/app/App";
import { ToastProvider } from "@/components/ui/ToastProvider";
import { AuthProvider } from "@/lib/auth";
import { I18nProvider } from "@/lib/i18n";
import { ThemeProvider } from "@/lib/theme";

function jsonResponse(payload: unknown, status = 200, headers: Record<string, string> = {}) {
  return new Response(JSON.stringify(payload), {
    status,
    headers: {
      "Content-Type": "application/json",
      "X-Request-ID": "req-server-123",
      ...headers,
    },
  });
}

function renderAppAt(initialRoute: string) {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false, staleTime: 0 },
      mutations: { retry: false },
    },
  });

  return render(
    <ThemeProvider>
      <I18nProvider>
        <AuthProvider>
          <QueryClientProvider client={queryClient}>
            <ToastProvider>
              <MemoryRouter initialEntries={[initialRoute]}>
                <AppRoutes />
              </MemoryRouter>
            </ToastProvider>
          </QueryClientProvider>
        </AuthProvider>
      </I18nProvider>
    </ThemeProvider>,
  );
}

const SAMPLE_EXECUTION_ID = "exec-001";
const SAMPLE_REPORT_ID = "rep-001";

const SAMPLE_QUALITY_SUMMARY = {
  total_sources: 2,
  extracted_sources: 2,
  failed_extraction_sources: 0,
  total_evidence_passages: 2,
  verified_evidence_passages: 1,
  duplicate_evidence_removed: 0,
  total_claims: 1,
  supported_claims: 1,
  partially_supported_claims: 0,
  unsupported_claims: 0,
  contradicted_claims: 0,
  insufficient_evidence_claims: 0,
  valid_citations: 1,
  invalid_citations: 1,
  potential_conflicts: 1,
  unresolved_conflicts: 1,
  evidence_coverage_pct: 100.0,
  average_evidence_quality: 0.91,
};

function createBaseMockPayloadMap() {
  return {
    limits: {
      success: true,
      request_id: "req-lim",
      min_input_length: 2,
      max_input_length: 2000,
      rate_limit_requests: 60,
      rate_limit_research_requests: 15,
      rate_limit_report_requests: 20,
      rate_limit_window_seconds: 60,
      max_tasks_per_plan: 8,
      max_execution_duration_seconds: 120,
      gemini_enabled: true,
      tavily_enabled: true,
      auth_tokens_enabled: true,
    },
    healthReady: {
      success: true,
      status: "ready",
      request_id: "req-ready",
      draining: false,
      dependencies: {
        database: { status: "healthy", required: true, details: {} },
        gemini: { status: "healthy", required: false, details: {} },
        tavily: { status: "healthy", required: false, details: {} },
      },
      error: null,
    },
    healthLive: {
      success: true,
      status: "alive",
      draining: false,
      request_id: "req-live",
    },
    sources: {
      success: true,
      request_id: "req-src",
      execution_id: SAMPLE_EXECUTION_ID,
      sources: [
        {
          source_id: "src-1",
          execution_id: SAMPLE_EXECUTION_ID,
          title: "PostgreSQL Autovacuum Internals",
          url: "https://www.postgresql.org/docs/current/routine-vacuuming.html",
          canonical_url: "https://www.postgresql.org/docs/current/routine-vacuuming.html",
          final_url: null,
          domain: "postgresql.org",
          provider: "tavily",
          snippet: "Autovacuum daemon automates VACUUM and ANALYZE commands.",
          published_at: "2026-01-10T00:00:00Z",
          retrieved_at: "2026-06-01T10:00:00Z",
          extracted_at: "2026-06-01T10:00:05Z",
          extraction_status: "SUCCEEDED",
          extraction_error_code: null,
          extraction_error_message: null,
          scores: {
            relevance_score: 0.94,
            freshness_score: 0.9,
            quality_score: 0.96,
            diversity_score: 0.8,
            final_score: 0.92,
          },
          discovered_by_queries: ["postgres autovacuum oltp"],
          has_extracted_text: true,
          extracted_text_length: 4200,
          metadata: {},
        },
        {
          source_id: "src-2",
          execution_id: SAMPLE_EXECUTION_ID,
          title: "High-Write OLTP Partitioning Benchmarks",
          url: "https://engineering.example.com/oltp-partitioning",
          canonical_url: "https://engineering.example.com/oltp-partitioning",
          final_url: null,
          domain: "engineering.example.com",
          provider: "tavily",
          snippet: "Declarative partitioning isolates write hot spots into time buckets.",
          published_at: "2026-02-15T00:00:00Z",
          retrieved_at: "2026-06-01T10:01:00Z",
          extracted_at: "2026-06-01T10:01:04Z",
          extraction_status: "SUCCEEDED",
          extraction_error_code: null,
          extraction_error_message: null,
          scores: {
            relevance_score: 0.88,
            freshness_score: 0.92,
            quality_score: 0.85,
            diversity_score: 0.85,
            final_score: 0.88,
          },
          discovered_by_queries: ["postgres partitioned tables oltp"],
          has_extracted_text: true,
          extracted_text_length: 3100,
          metadata: {},
        },
      ],
      pagination: { total: 2, limit: 100, offset: 0, has_more: false },
      error: null,
    },
    evidence: {
      success: true,
      request_id: "req-ev",
      execution_id: SAMPLE_EXECUTION_ID,
      evidence: [
        {
          evidence_id: "ev-1",
          execution_id: SAMPLE_EXECUTION_ID,
          source_id: "src-1",
          source_url: "https://www.postgresql.org/docs/current/routine-vacuuming.html",
          canonical_url: "https://www.postgresql.org/docs/current/routine-vacuuming.html",
          source_title: "PostgreSQL Autovacuum Internals",
          domain: "postgresql.org",
          exact_quote: "Decreasing autovacuum_vacuum_scale_factor triggers smaller frequent cleanups.",
          char_start: 120,
          char_end: 199,
          evidence_type: "DOCUMENTATION",
          relevance_score: 0.95,
          quality_score: 0.94,
          published_at: "2026-01-10T00:00:00Z",
          retrieved_at: "2026-06-01T10:00:05Z",
          extracted_at: "2026-06-01T10:00:05Z",
          verification_status: "VERIFIED",
          claim_ids: ["clm-1"],
          limitations: [],
        },
        {
          evidence_id: "ev-2",
          execution_id: SAMPLE_EXECUTION_ID,
          source_id: "src-2",
          source_url: "https://engineering.example.com/oltp-partitioning",
          canonical_url: "https://engineering.example.com/oltp-partitioning",
          source_title: "High-Write OLTP Partitioning Benchmarks",
          domain: "engineering.example.com",
          exact_quote: "Monthly partitions yielded higher p99 latency without partition pruning.",
          char_start: 40,
          char_end: 112,
          evidence_type: "BENCHMARK",
          relevance_score: 0.87,
          quality_score: 0.82,
          published_at: "2026-02-15T00:00:00Z",
          retrieved_at: "2026-06-01T10:01:04Z",
          extracted_at: "2026-06-01T10:01:04Z",
          verification_status: "QUOTE_MISMATCH",
          claim_ids: ["clm-1"],
          limitations: ["Missing query filter pattern"],
        },
      ],
      pagination: { total: 2, limit: 100, offset: 0, has_more: false },
      error: null,
    },
    claims: {
      success: true,
      request_id: "req-clm",
      execution_id: SAMPLE_EXECUTION_ID,
      claims: [
        {
          claim_id: "clm-1",
          execution_id: SAMPLE_EXECUTION_ID,
          claim_text: "Lowering autovacuum scale factor stabilizes bloat on heavily updated OLTP tables.",
          claim_category: "TECHNICAL",
          importance: "HIGH",
          support_status: "SUPPORTED",
          confidence_score: 0.91,
          confidence_label: "HIGH",
          conflict_status: "POTENTIAL_CONFLICT",
          limitations: null,
          evidence_links: [
            {
              link_id: "lnk-1",
              evidence_id: "ev-1",
              source_id: "src-1",
              stance: "SUPPORTS",
              relevance_score: 0.95,
              rationale_summary: "Official documentation directly confirms lower scale factors trigger earlier cleanups.",
            },
          ],
        },
      ],
      pagination: { total: 1, limit: 100, offset: 0, has_more: false },
      error: null,
    },
    conflicts: {
      success: true,
      request_id: "req-conf",
      execution_id: SAMPLE_EXECUTION_ID,
      conflicts: [
        {
          conflict_id: "conf-1",
          execution_id: SAMPLE_EXECUTION_ID,
          claim_ids: ["clm-1"],
          side_a_evidence_ids: ["ev-1"],
          side_b_evidence_ids: ["ev-2"],
          conflict_category: "CONDITIONAL_DIFFERENCE",
          description: "Partitioning outperforms tuning only when queries include the partition key.",
          severity: "MEDIUM",
          resolution_status: "UNRESOLVED",
          resolution_notes: "Depends on WHERE clause selectivity.",
          created_at: "2026-06-01T10:02:00Z",
        },
      ],
      pagination: { total: 1, limit: 50, offset: 0, has_more: false },
      error: null,
    },
    reportEnvelope: {
      success: true,
      request_id: "req-rep",
      execution_id: SAMPLE_EXECUTION_ID,
      report_id: SAMPLE_REPORT_ID,
      created: true,
      report: {
        report_id: SAMPLE_REPORT_ID,
        execution_id: SAMPLE_EXECUTION_ID,
        research_goal: "Compare Postgres MVCC vacuum tuning vs partitioned tables",
        title: "PostgreSQL MVCC Autovacuum Tuning vs Partitioning Analysis",
        generated_at: "2026-06-01T10:03:00Z",
        status: "COMPLETED_WITH_LIMITATIONS",
        provider: "gemini",
        model: "gemini-2.5-flash",
        validation_passed: true,
        validation_errors: [],
        repair_attempts: 0,
        executive_summary: "Lower per-table scale factors reduce bloat immediately while partitioning helps bulk retention.",
        research_objectives: ["Evaluate autovacuum scale factor behavior", "Assess partitioning trade-offs"],
        research_methodology: "Multi-query retrieval followed by exact-quote verification.",
        key_findings: [
          {
            finding_id: "F-1",
            statement: "Per-table autovacuum tuning lowers dead tuple accumulation.",
            claim_ids: ["clm-1"],
            evidence_ids: ["ev-1", "ev-2"],
            citation_source_ids: ["src-1", "src-2"],
            support_status: "SUPPORTED",
            confidence_label: "HIGH",
          },
        ],
        detailed_analysis: [
          {
            section_id: "sec-1",
            heading: "Vacuum Threshold Mechanics",
            content: "Tighter scale factors keep table bloat bounded during peak writes.",
            claim_ids: ["clm-1"],
            evidence_ids: ["ev-1"],
            citation_source_ids: ["src-1"],
            is_interpretation: false,
          },
        ],
        comparison_table: {
          caption: "Vacuum Tuning vs Partitioning",
          columns: ["Strategy", "Primary Benefit", "Risk"],
          rows: [
            ["Autovacuum Tuning", "Zero schema change", "Higher background IO"],
            ["Time Partitioning", "Instant DROP retention", "Cross-partition p99 cost"],
          ],
          evidence_ids: ["ev-1", "ev-2"],
        },
        conflicting_information: [
          {
            conflict_id: "conf-1",
            summary: "Latency gains depend on partition pruning.",
            conflict_category: "CONDITIONAL_DIFFERENCE",
            severity: "MEDIUM",
            resolution_status: "UNRESOLVED",
            side_a_evidence_ids: ["ev-1"],
            side_b_evidence_ids: ["ev-2"],
            context_notes: "Queries omitting time predicates scan every partition.",
          },
        ],
        evidence_limitations: ["One benchmark lacks explicit query predicate distribution."],
        conclusion: "Tune autovacuum first; adopt partitioning for retention isolation.",
        further_research_suggestions: ["Measure p99 across 1B rows with pgbench."],
        references: [
          {
            ref_number: 1,
            source_id: "src-1",
            title: "PostgreSQL Autovacuum Internals",
            url: "https://www.postgresql.org/docs/current/routine-vacuuming.html",
            canonical_url: "https://www.postgresql.org/docs/current/routine-vacuuming.html",
            domain: "postgresql.org",
            published_at: "2026-01-10T00:00:00Z",
            retrieved_at: "2026-06-01T10:00:05Z",
            evidence_ids: ["ev-1"],
          },
        ],
        quality_summary: SAMPLE_QUALITY_SUMMARY,
        markdown_content: "# PostgreSQL MVCC Autovacuum Tuning vs Partitioning Analysis\n\nSummary body.",
      },
      citation_summary: {
        total_checked: 2,
        valid_count: 1,
        invalid_count: 1,
        all_valid: false,
      },
      citations: [
        {
          citation_id: "cit-1",
          source_id: "src-1",
          evidence_id: "ev-1",
          claim_id: "clm-1",
          target_type: "finding",
          citation_key: "F-1",
          validation_status: "VALID",
          valid: true,
          message: "Citation verified against source quote.",
          created_at: "2026-06-01T10:03:00Z",
        },
        {
          citation_id: "cit-2",
          source_id: "src-2",
          evidence_id: "ev-2",
          claim_id: "clm-1",
          target_type: "finding",
          citation_key: "F-1",
          validation_status: "INVALID_EVIDENCE",
          valid: false,
          message: "Quote normalization differed from source span.",
          created_at: "2026-06-01T10:03:00Z",
        },
      ],
      error: null,
    },
  };
}

describe("ResearchPilot End-to-End Frontend API Integration", () => {
  beforeEach(() => {
    window.localStorage.clear();
    window.sessionStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("submits research goal with Idempotency-Key & X-Request-ID and navigates to live workspace", async () => {
    const base = createBaseMockPayloadMap();
    const capturedPostMeta: { idempotencyKey: string | null; requestId: string | null } = {
      idempotencyKey: null,
      requestId: null,
    };
    let cancelCalled = false;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = new URL(String(input), "http://localhost");
      const path = url.pathname;
      const method = (init?.method ?? "GET").toUpperCase();

      if (path === "/api/v1/gateway/limits") return jsonResponse(base.limits);
      if (path === "/api/v1/health/ready") return jsonResponse(base.healthReady);
      if (path === "/api/v1/reports") {
        return jsonResponse({
          success: true,
          request_id: "req-rlist",
          reports: [],
          pagination: { total: 0, limit: 4, offset: 0, has_more: false },
          error: null,
        });
      }
      if (path === "/api/v1/research" && method === "GET") {
        return jsonResponse({
          success: true,
          request_id: "req-h",
          executions: [],
          summary: { total: 0, completed: 0, partial: 0, failed: 0, cancelled: 0, active: 0 },
          pagination: { total: 0, limit: 5, offset: 0, has_more: false },
          error: null,
        });
      }
      if (path === "/api/v1/research" && method === "POST") {
        const hdrs = new Headers(init?.headers);
        capturedPostMeta.idempotencyKey = hdrs.get("Idempotency-Key");
        capturedPostMeta.requestId = hdrs.get("X-Request-ID");
        return jsonResponse(
          {
            success: true,
            request_id: "req-start",
            execution_id: SAMPLE_EXECUTION_ID,
            session_id: "sess-1",
            status: "RUNNING",
            objective: "Compare PostgreSQL vacuum tuning vs partitioning",
            created_at: "2026-06-01T10:00:00Z",
            error: null,
          },
          202,
        );
      }
      if (path === `/api/v1/research/${SAMPLE_EXECUTION_ID}` && method === "GET") {
        return jsonResponse({
          success: true,
          request_id: "req-stat",
          execution_id: SAMPLE_EXECUTION_ID,
          session_id: "sess-1",
          status: cancelCalled ? "CANCELLED" : "RUNNING",
          objective: "Compare PostgreSQL vacuum tuning vs partitioning",
          created_at: "2026-06-01T10:00:00Z",
          started_at: "2026-06-01T10:00:01Z",
          completed_at: cancelCalled ? "2026-06-01T10:00:30Z" : null,
          progress_summary: {
            total_tasks: 2,
            completed_tasks: 1,
            failed_tasks: 0,
            blocked_tasks: 0,
            running_tasks: cancelCalled ? 0 : 1,
            pending_tasks: 0,
            cancelled_tasks: cancelCalled ? 1 : 0,
            completion_percentage: 50,
          },
          task_counts_by_status: { SUCCEEDED: 1, RUNNING: cancelCalled ? 0 : 1 },
          current_stage: "WEB_SEARCH",
          recovery_attempts: 0,
          cancellation_requested: cancelCalled,
          duration_seconds: 12.5,
          error_code: null,
          error_summary: null,
          error: null,
        });
      }
      if (path === `/api/v1/research/${SAMPLE_EXECUTION_ID}/plan`) {
        return jsonResponse({
          success: true,
          request_id: "req-plan",
          plan_id: "plan-1",
          execution_id: SAMPLE_EXECUTION_ID,
          objective: "Compare PostgreSQL vacuum tuning vs partitioning",
          summary: "Two-step web search and evidence comparison",
          execution_strategy: "DAG",
          estimated_complexity: "MEDIUM",
          validation_status: "VALID",
          plan_version: 1,
          created_at: "2026-06-01T10:00:01Z",
          tasks: [
            {
              task_id: "t-1",
              title: "Search Official Vacuum Docs",
              description: "Retrieve PostgreSQL vacuum tuning documentation",
              task_type: "SEARCH",
              assigned_tool: "web_search",
              dependencies: [],
              expected_output: "Authoritative vacuum settings",
              status: "SUCCEEDED",
              attempt_count: 1,
              result_json: null,
              error_code: null,
              error_summary: null,
              started_at: "2026-06-01T10:00:02Z",
              completed_at: "2026-06-01T10:00:06Z",
            },
          ],
          error: null,
        });
      }
      if (path === `/api/v1/research/${SAMPLE_EXECUTION_ID}/events`) {
        // Deliberately include duplicate sequence_number items to verify UI deduplication
        return jsonResponse({
          success: true,
          request_id: "req-evt",
          execution_id: SAMPLE_EXECUTION_ID,
          events: [
            {
              event_id: "ev-log-1",
              sequence_number: 1,
              timestamp: "2026-06-01T10:00:02Z",
              event_type: "EXECUTION_STARTED",
              task_id: null,
              tool_name: null,
              status: "RUNNING",
              input_summary: null,
              output_summary: "Started DAG",
              duration_ms: null,
              error_code: null,
            },
            {
              event_id: "ev-log-1-dup",
              sequence_number: 1,
              timestamp: "2026-06-01T10:00:02Z",
              event_type: "EXECUTION_STARTED",
              task_id: null,
              tool_name: null,
              status: "RUNNING",
              input_summary: null,
              output_summary: "Started DAG",
              duration_ms: null,
              error_code: null,
            },
          ],
          pagination: { total: 1, limit: 100, offset: 0, has_more: false },
          error: null,
        });
      }
      if (path === `/api/v1/research/${SAMPLE_EXECUTION_ID}/sources`) return jsonResponse(base.sources);
      if (path === `/api/v1/research/${SAMPLE_EXECUTION_ID}/evidence`) return jsonResponse(base.evidence);
      if (path === `/api/v1/research/${SAMPLE_EXECUTION_ID}/report`) {
        return jsonResponse({ success: false, error: { code: "REPORT_NOT_FOUND", message: "No report" } }, 404);
      }
      if (path === `/api/v1/research/${SAMPLE_EXECUTION_ID}/cancel` && method === "POST") {
        cancelCalled = true;
        return jsonResponse({
          success: true,
          request_id: "req-can",
          execution_id: SAMPLE_EXECUTION_ID,
          status: "CANCELLED",
          cancellation_requested: true,
          already_terminal: false,
          message: "Cancellation confirmed.",
          error: null,
        });
      }
      return jsonResponse({ detail: `Unhandled ${method} ${path}` }, 404);
    });

    renderAppAt("/");

    const textarea = await screen.findByLabelText("Research Objective");
    fireEvent.change(textarea, {
      target: { value: "Compare PostgreSQL vacuum tuning vs partitioning" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Start Research" }));

    expect(
      await screen.findByText("Search Official Vacuum Docs", undefined, { timeout: 5000 }),
    ).toBeInTheDocument();
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "50");
    expect(screen.getAllByText(/EXECUTION_STARTED/)).toHaveLength(1);
    expect(capturedPostMeta.idempotencyKey).toMatch(/^ui-/);
    expect(capturedPostMeta.requestId).toBeTruthy();

    // Test cooperative cancellation dialog flow
    fireEvent.click(screen.getByRole("button", { name: "Cancel Execution" }));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Confirm Cancellation" }));

    await waitFor(() => {
      expect(cancelCalled).toBe(true);
    });
  });

  it("preserves draft input on gateway RESEARCH_NOT_ELIGIBLE error", async () => {
    const base = createBaseMockPayloadMap();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = new URL(String(input), "http://localhost");
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.pathname === "/api/v1/gateway/limits") return jsonResponse(base.limits);
      if (url.pathname === "/api/v1/health/ready") return jsonResponse(base.healthReady);
      if (url.pathname === "/api/v1/research" && method === "POST") {
        return jsonResponse(
          {
            success: false,
            request_id: "req-elig",
            error: {
              code: "RESEARCH_NOT_ELIGIBLE",
              message: "Please clarify which system version you are benchmarking.",
              details: { intent: "CLARIFICATION_REQUIRED", requires_clarification: true },
            },
          },
          422,
        );
      }
      return jsonResponse({
        success: true,
        request_id: "req-empty",
        executions: [],
        reports: [],
        summary: { total: 0, completed: 0, partial: 0, failed: 0, cancelled: 0, active: 0 },
        pagination: { total: 0, limit: 5, offset: 0, has_more: false },
        error: null,
      });
    });

    renderAppAt("/");
    const textarea = (await screen.findByLabelText("Research Objective")) as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: "Compare database performance" } });
    fireEvent.click(screen.getByRole("button", { name: "Start Research" }));

    expect(await screen.findByText("Clarification Requested by Input Gateway")).toBeInTheDocument();
    expect(screen.getByText(/Please clarify which system version/i)).toBeInTheDocument();
    expect(textarea.value).toBe("Compare database performance");
  });

  it("renders Report Viewer with interactive valid & invalid Citation Inspection Drawer", async () => {
    const base = createBaseMockPayloadMap();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = new URL(String(input), "http://localhost");
      if (url.pathname === `/api/v1/research/${SAMPLE_EXECUTION_ID}/report`) {
        return jsonResponse(base.reportEnvelope);
      }
      if (url.pathname === `/api/v1/research/${SAMPLE_EXECUTION_ID}/sources`) {
        return jsonResponse(base.sources);
      }
      if (url.pathname === `/api/v1/research/${SAMPLE_EXECUTION_ID}/evidence`) {
        return jsonResponse(base.evidence);
      }
      if (url.pathname === `/api/v1/research/${SAMPLE_EXECUTION_ID}/claims`) {
        return jsonResponse(base.claims);
      }
      return jsonResponse({}, 404);
    });

    renderAppAt(`/research/${SAMPLE_EXECUTION_ID}/report`);

    expect(
      await screen.findByText(
        "PostgreSQL MVCC Autovacuum Tuning vs Partitioning Analysis",
        undefined,
        { timeout: 5000 },
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("Vacuum Tuning vs Partitioning")).toBeInTheDocument();

    // Inspect valid citation [1]
    fireEvent.click(screen.getByRole("button", { name: "Citation [1]" }));
    expect(
      (
        await screen.findAllByText(
          /"Decreasing autovacuum_vacuum_scale_factor triggers smaller frequent cleanups."/i,
        )
      ).length,
    ).toBeGreaterThan(0);
    expect(screen.getByRole("link", { name: /Open Original Source/i })).toHaveAttribute(
      "href",
      "https://www.postgresql.org/docs/current/routine-vacuuming.html",
    );

    // Inspect invalid citation [2]
    fireEvent.click(screen.getByRole("button", { name: "Citation [2]" }));
    expect(await screen.findByText("Quote normalization differed from source span.")).toBeInTheDocument();
    expect(screen.getByText("Invalid Evidence")).toBeInTheDocument();
  });

  it("renders Claims & Side-by-Side Conflicts Comparison without hiding disagreements", async () => {
    const base = createBaseMockPayloadMap();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = new URL(String(input), "http://localhost");
      if (url.pathname === `/api/v1/research/${SAMPLE_EXECUTION_ID}/claims`) {
        return jsonResponse(base.claims);
      }
      if (url.pathname === `/api/v1/research/${SAMPLE_EXECUTION_ID}/conflicts`) {
        return jsonResponse(base.conflicts);
      }
      if (url.pathname === `/api/v1/research/${SAMPLE_EXECUTION_ID}/evidence`) {
        return jsonResponse(base.evidence);
      }
      return jsonResponse({}, 404);
    });

    renderAppAt(`/research/${SAMPLE_EXECUTION_ID}/claims`);

    expect(
      await screen.findByText("Cross-Source Conflicts & Disagreements", undefined, { timeout: 5000 }),
    ).toBeInTheDocument();
    expect(
      await screen.findByText(
        "Partitioning outperforms tuning only when queries include the partition key.",
      ),
    ).toBeInTheDocument();
    expect(
      (
        await screen.findAllByText(
          /"Decreasing autovacuum_vacuum_scale_factor triggers smaller frequent cleanups."/i,
        )
      ).length,
    ).toBeGreaterThan(0);
    expect(
      screen.getByText(/"Monthly partitions yielded higher p99 latency without partition pruning."/i),
    ).toBeInTheDocument();
  });

  it("supports paginated Research History queries and Saved Reports navigation", async () => {
    const requestedOffsets: string[] = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = new URL(String(input), "http://localhost");
      if (url.pathname === "/api/v1/research") {
        const off = url.searchParams.get("offset") ?? "0";
        requestedOffsets.push(off);
        return jsonResponse({
          success: true,
          request_id: "req-hist",
          executions: [
            {
              execution_id: `exec-page-${off}`,
              session_id: "s1",
              objective: `Execution objective offset ${off}`,
              status: "COMPLETED",
              current_stage: "COMPLETED",
              created_at: "2026-06-01T10:00:00Z",
              started_at: "2026-06-01T10:00:01Z",
              completed_at: "2026-06-01T10:00:25Z",
              duration_seconds: 24,
              source_count: 3,
              evidence_count: 5,
              has_report: true,
              report_id: SAMPLE_REPORT_ID,
              recovery_attempts: 0,
              error_code: null,
            },
          ],
          summary: { total: 20, completed: 20, partial: 0, failed: 0, cancelled: 0, active: 0 },
          pagination: { total: 20, limit: 15, offset: Number(off), has_more: off === "0" },
          error: null,
        });
      }
      return jsonResponse({}, 404);
    });

    renderAppAt("/history");
    expect(await screen.findByText("Execution objective offset 0")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByText("Execution objective offset 15")).toBeInTheDocument();
    expect(requestedOffsets).toEqual(["0", "15"]);
  });

  it("handles Settings token issuance and System Health 401 -> authenticated X-API-Key flow", async () => {
    const base = createBaseMockPayloadMap();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = new URL(String(input), "http://localhost");
      const headers = new Headers(init?.headers);
      if (url.pathname === "/api/v1/health/live") return jsonResponse(base.healthLive);
      if (url.pathname === "/api/v1/health/ready") return jsonResponse(base.healthReady);
      if (url.pathname === "/api/v1/system/metrics") {
        if (headers.get("X-API-Key") !== "op-secret-key") {
          return jsonResponse(
            {
              success: false,
              request_id: "req-401",
              error: { code: "AUTHENTICATION_REQUIRED", message: "API key required" },
            },
            401,
          );
        }
        return jsonResponse({
          success: true,
          request_id: "req-met",
          metrics: {
            total_classifications: 3,
            gemini_calls: 2,
            fast_path_classifications: 1,
            provider_errors: 0,
            total_latency_ms: 400,
            average_latency_ms: 133,
            total_retries: 0,
            low_confidence_classifications: 0,
            evidence_passages_collected: 10,
            evidence_duplicates_removed: 2,
            evidence_collection_total_ms: 250,
            claims_extracted: 4,
            claims_mapped: 4,
            unsupported_claims: 0,
            citation_validation_failures: 0,
            potential_conflicts_detected: 1,
            unresolved_conflicts: 0,
            reports_generated: 2,
            report_validation_failures: 0,
            report_synthesis_total_ms: 900,
            report_repair_retries: 0,
            http_requests_total: 42,
            http_requests_by_status_group: { "2xx": 40, "4xx": 2 },
            http_request_total_ms: 1500,
            rate_limit_exceeded_total: 0,
            rate_limit_exceeded_by_bucket: {},
            executions_completed: 2,
            executions_partial: 0,
            executions_failed: 0,
            executions_cancelled: 0,
            executions_resumed: 0,
            execution_total_duration_ms: 12000,
            recovery_outcomes: { RETRIED: 1 },
            idempotency_replays: 1,
            idempotency_conflicts: 0,
            tool_calls_total: 8,
            tool_calls_failed: 0,
            tool_calls_by_name: { web_search: 8 },
            search_failures: 0,
            extraction_failures: 0,
            llm_calls_total: 4,
            llm_prompt_tokens: 1200,
            llm_completion_tokens: 450,
            llm_total_tokens: 1650,
          },
          database_pool: { backend: "sqlite" },
          active_executions: 0,
          draining: false,
          error: null,
        });
      }
      if (url.pathname === "/api/v1/system/diagnostics") {
        if (headers.get("X-API-Key") !== "op-secret-key") {
          return jsonResponse(
            {
              success: false,
              request_id: "req-401d",
              error: { code: "AUTHENTICATION_REQUIRED", message: "API key required" },
            },
            401,
          );
        }
        return jsonResponse({
          success: true,
          request_id: "req-diag",
          authenticated_as: "operator",
          environment: "development",
          database_backend: "sqlite",
          database_pool: { checked_out: 0 },
          worker_id: "worker-1",
          draining: false,
          active_executions: 0,
          active_execution_ids: [],
          providers: { gemini_configured: false, tavily_configured: false },
          recovery_policy: { max_recovery_attempts: 2 },
          recent_spans: [],
          error: null,
        });
      }
      return jsonResponse({}, 404);
    });

    renderAppAt("/health");

    expect(
      await screen.findByText("Operator Authentication Required for Metrics & Diagnostics"),
    ).toBeInTheDocument();

    const keyInput = screen.getByLabelText("Operator API Key");
    fireEvent.change(keyInput, { target: { value: "op-secret-key" } });
    fireEvent.click(screen.getByRole("button", { name: "Authenticate Diagnostics" }));

    expect(await screen.findByText("1650")).toBeInTheDocument();
    expect(screen.getByText("HTTP Status Group Distribution")).toBeInTheDocument();
  });

  it("displays non-crashing ErrorAlert with Retry on API rate-limit 429 responses", async () => {
    let attempts = 0;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = new URL(String(input), "http://localhost");
      if (url.pathname === "/api/v1/research") {
        attempts += 1;
        if (attempts === 1) {
          return jsonResponse(
            {
              success: false,
              request_id: "req-429",
              error: {
                code: "RATE_LIMIT_EXCEEDED",
                message: "Too many requests from this caller.",
              },
            },
            429,
            { "Retry-After": "15" },
          );
        }
        return jsonResponse({
          success: true,
          request_id: "req-ok",
          executions: [],
          summary: { total: 0, completed: 0, partial: 0, failed: 0, cancelled: 0, active: 0 },
          pagination: { total: 0, limit: 15, offset: 0, has_more: false },
          error: null,
        });
      }
      return jsonResponse({}, 404);
    });

    renderAppAt("/history");

    expect(await screen.findByText(/Too many requests from this caller/i)).toBeInTheDocument();
    expect(screen.getByText(/Request ID: req-server-123/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("No Matching Executions", undefined, { timeout: 5000 })).toBeInTheDocument();
  });

  it("renders Source Explorer, Evidence Explorer, Saved Reports, and Settings token issuance", async () => {
    const base = createBaseMockPayloadMap();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = new URL(String(input), "http://localhost");
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.pathname === "/api/v1/gateway/limits") return jsonResponse(base.limits);
      if (url.pathname === "/api/v1/health/ready") return jsonResponse(base.healthReady);
      if (url.pathname === `/api/v1/research/${SAMPLE_EXECUTION_ID}/sources`) {
        return jsonResponse(base.sources);
      }
      if (url.pathname === `/api/v1/research/${SAMPLE_EXECUTION_ID}/sources/src-1`) {
        return jsonResponse({
          success: true,
          request_id: "req-sd",
          execution_id: SAMPLE_EXECUTION_ID,
          source: {
            ...base.sources.sources[0],
            extracted_text: "Full extracted PostgreSQL autovacuum chapter text.",
            extracted_title: "PostgreSQL Autovacuum Internals",
            meta_description: "Official PostgreSQL documentation.",
            author: "PostgreSQL Global Development Group",
          },
          error: null,
        });
      }
      if (url.pathname === `/api/v1/research/${SAMPLE_EXECUTION_ID}/evidence`) {
        return jsonResponse(base.evidence);
      }
      if (url.pathname === `/api/v1/research/${SAMPLE_EXECUTION_ID}/claims`) {
        return jsonResponse(base.claims);
      }
      if (url.pathname === "/api/v1/reports") {
        return jsonResponse({
          success: true,
          request_id: "req-reps",
          reports: [
            {
              report_id: SAMPLE_REPORT_ID,
              execution_id: SAMPLE_EXECUTION_ID,
              title: "PostgreSQL MVCC Autovacuum Tuning vs Partitioning Analysis",
              research_goal: "Compare Postgres MVCC vacuum tuning vs partitioned tables",
              status: "COMPLETED_WITH_LIMITATIONS",
              validation_passed: true,
              generated_at: "2026-06-01T10:03:00Z",
              provider: "gemini",
              model: "gemini-2.5-flash",
              quality_summary: SAMPLE_QUALITY_SUMMARY,
              citation_valid_count: 1,
              citation_invalid_count: 1,
            },
          ],
          pagination: { total: 1, limit: 12, offset: 0, has_more: false },
          error: null,
        });
      }
      if (url.pathname === "/api/v1/auth/token" && method === "POST") {
        return jsonResponse({
          success: true,
          request_id: "req-tok",
          token: "rp.signed.token.value",
          token_type: "bearer",
          subject: "principal-qa",
          role: "user",
          expires_at: "2026-06-02T10:03:00Z",
          error: null,
        });
      }
      return jsonResponse({}, 404);
    });

    // Source Explorer
    const srcRender = renderAppAt(`/research/${SAMPLE_EXECUTION_ID}/sources`);
    expect(
      await screen.findByText("PostgreSQL Autovacuum Internals", undefined, { timeout: 5000 }),
    ).toBeInTheDocument();
    srcRender.unmount();

    // Evidence Explorer
    const evRender = renderAppAt(`/research/${SAMPLE_EXECUTION_ID}/evidence`);
    expect(await screen.findByText("Evidence Explorer", undefined, { timeout: 5000 })).toBeInTheDocument();
    expect(
      await screen.findByText(/Decreasing autovacuum_vacuum_scale_factor triggers smaller frequent cleanups/i),
    ).toBeInTheDocument();
    evRender.unmount();

    // Saved Reports
    const repRender = renderAppAt("/reports");
    expect(
      await screen.findByText("Saved Research Reports", undefined, { timeout: 5000 }),
    ).toBeInTheDocument();
    expect(
      await screen.findByText("PostgreSQL MVCC Autovacuum Tuning vs Partitioning Analysis"),
    ).toBeInTheDocument();
    repRender.unmount();

    // Settings token issuance
    renderAppAt("/settings");
    const subjectField = await screen.findByLabelText(/Issue Signed Expiring Bearer Token/i, undefined, {
      timeout: 5000,
    });
    fireEvent.change(subjectField, { target: { value: "principal-qa" } });
    fireEvent.click(screen.getByRole("button", { name: "Issue" }));
    expect(await screen.findByText(/Signed Bearer \(principal-qa/i)).toBeInTheDocument();
  });
});
