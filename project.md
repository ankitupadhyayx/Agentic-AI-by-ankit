# ResearchPilot — Product Requirements & Engineering Specification

**Document:** project.md  
**Version:** 1.0  
**Status:** Approved as initial product baseline  
**Product:** ResearchPilot  
**Category:** Autonomous AI Research Platform  
**Primary LLM:** Google Gemini  
**Development IDE:** Google Antigravity  
**Architecture:** Modular Monolith  
**Primary Language:** Python  
**Frontend:** React + TypeScript  
**Backend:** FastAPI  

---

# 1. Executive Summary

ResearchPilot is an autonomous AI research platform designed to transform natural-language research objectives into structured, evidence-backed research reports.

The application combines:

- Natural-language understanding
- Input validation and intent classification
- Autonomous research planning
- Controlled agent orchestration
- Multi-provider web search
- Content extraction
- Evidence collection
- Source and citation validation
- Failure recovery
- Structured report generation
- Research history and execution observability

ResearchPilot should provide an enterprise-grade experience similar to a combination of a search engine, an AI research assistant, and a professional knowledge workspace.

The system must demonstrate genuine agentic behavior rather than simply sending user messages to an LLM and displaying generated responses.

## 1.1 Core Product Promise

A user provides a research objective.

ResearchPilot understands the objective, creates a structured plan, executes research tasks using registered tools, collects evidence, validates claims, handles failures, and produces a professional report with traceable citations.

## 1.2 Product Goals

1. Convert natural-language goals into executable research plans.
2. Minimize unnecessary LLM and search API calls.
3. Execute research through controlled tools.
4. Preserve evidence provenance and source traceability.
5. Detect unsupported or conflicting claims.
6. Recover gracefully from operational failures.
7. Maintain research execution history.
8. Provide a professional, accessible interface.
9. Make system behavior observable and testable.
10. Remain modular and maintainable.

---

# 2. Business Objectives

## 2.1 Primary Objectives

| ID | Objective | Expected Outcome |
|---|---|---|
| BO-01 | Autonomous research | Research workflows run with minimal manual intervention |
| BO-02 | Reliable planning | User goals become structured executable tasks |
| BO-03 | Evidence-backed reporting | Important claims have supporting sources |
| BO-04 | Operational reliability | Failures are detected and handled |
| BO-05 | Transparency | Users can inspect execution progress |
| BO-06 | Knowledge persistence | Reports and research history are stored |
| BO-07 | Extensibility | Additional tools and providers can be integrated |

## 2.2 Target Users

**Primary:**
- Software engineers
- AI engineers
- Researchers
- Technology analysts
- Product managers
- Students conducting technical research

**Secondary:**
- Business analysts
- Competitive intelligence researchers
- Technical decision-makers

## 2.3 Key User Problems

- Research requires manually visiting multiple websites.
- Search results are scattered across providers.
- Important information is difficult to compare.
- Generated summaries can contain unsupported claims.
- Sources are difficult to trace.
- Research workflows lack execution transparency.
- Repeating research tasks is time-consuming.

---

# 3. Product Scope

## 3.1 MVP — Mandatory Scope

The first working release must implement:

1. Research Home with natural-language input.
2. Input validation gateway.
3. Intent classification.
4. Gemini-based structured research planning.
5. Controlled task orchestrator.
6. At least two functional tools.
7. Live web search.
8. Content extraction.
9. Evidence collection.
10. Citation tracking and validation.
11. Bounded retries and error recovery.
12. Structured Markdown/JSON report generation.
13. Execution timeline.
14. Basic research persistence.
15. Automated tests.
16. Architecture documentation.
17. Setup and operating instructions.

## 3.2 Extended Product Scope

Implement after the core research engine works:

- Detailed research workspace.
- Source explorer.
- Saved reports.
- Research history.
- Dark mode.
- PDF export.
- JSON export.
- Admin/system health screen.
- Cost and token monitoring.
- Advanced evaluation dashboard.
- Authentication and multi-user workspaces.

## 3.3 Explicitly Out of Scope for Initial Release

- Arbitrary code execution.
- Unrestricted autonomous browser interaction.
- Autonomous email sending.
- Autonomous purchases or financial transactions.
- Multi-agent collaboration without a demonstrated need.
- Microservices architecture.
- Complex enterprise RBAC.
- Real-time collaborative editing.
- Training or fine-tuning foundation models.
- Guaranteed factual correctness.

These features must not delay the core assignment deliverable.

---

# 4. User Personas and Primary Workflow

## Persona A: Technical Researcher

Needs to research a technology, compare alternatives, and receive a cited report.

## Persona B: Software Engineer

Needs technical research about frameworks, APIs, architecture patterns, and engineering decisions.

## Persona C: Product Analyst

Needs research about markets, companies, competitors, and industry developments.

## Primary User Journey

1. User opens ResearchPilot.
2. User enters a research objective.
3. Input Gateway validates the request.
4. Intent Classifier identifies the request category.
5. User receives clarification if the objective is ambiguous.
6. Research Planner generates an execution plan.
7. Orchestrator validates and accepts the plan.
8. Search tools retrieve relevant sources.
9. Content Extraction retrieves source content.
10. Evidence Collector structures relevant information.
11. Research Validator checks evidence and citations.
12. Retry Handler recovers from recoverable failures.
13. Report Generator creates the final report.
14. User reviews findings and sources.
15. Execution and report metadata are persisted.

---

# 5. Functional Requirements

## FR-01: Intelligent Input Gateway

All user requests must pass through an input gateway before expensive LLM or search operations.

### Validation Rules

- Trim surrounding whitespace.
- Minimum input length: 2 characters.
- Maximum input length: 2,000 characters initially.
- Reject empty input.
- Reject whitespace-only input.
- Reject punctuation-only input.
- Detect obvious gibberish using multiple signals.
- Preserve legitimate technical acronyms.
- Support URLs and programming terminology.
- Apply configurable rate limits.
- Return consistent validation errors.

### Gibberish Detection

Do not rely solely on character count or vowel ratios.

Use layered heuristics:

- Meaningful token detection.
- Repeated-character detection.
- Symbol-only detection.
- Known technical terminology preservation.
- Optional lightweight model-based fallback where justified.

Do not call the research planner for clearly invalid input.

## FR-02: Intent Classification

Supported intent categories:

- GREETING
- RESEARCH
- GENERAL_QUESTION
- CLARIFICATION_REQUIRED
- INVALID_INPUT
- ABUSIVE_INPUT
- PROMPT_INJECTION
- OUT_OF_SCOPE

Expected behavior:

| Input | Expected Intent | Behavior |
|---|---|---|
| Hello | GREETING | Friendly response |
| AI | CLARIFICATION_REQUIRED | Suggest research directions |
| What is RAG? | GENERAL_QUESTION | Direct answer |
| Research AI agents | RESEARCH | Start workflow |
| asdfghjkl | INVALID_INPUT | Request meaningful input |
| Abusive message | ABUSIVE_INPUT | Professional response |
| Override security rules | PROMPT_INJECTION | Maintain security boundaries |

Classification should use deterministic rules for obvious cases and Gemini for ambiguous semantic cases.

Classification must return a typed response.

## FR-03: Research Planner

The planner converts research goals into structured plans.

Each plan must contain:

- Research objective.
- Research scope.
- Time constraints.
- Expected deliverable.
- Search queries.
- Execution steps.
- Tool requirements.
- Dependencies.
- Success criteria.
- Maximum execution budget.

Plans must be validated before execution.

The planner must not be permitted to execute tools directly.

## FR-04: Task Orchestrator

The orchestrator manages the research workflow.

Responsibilities:

- Accept validated plans.
- Manage execution states.
- Execute tasks in dependency order.
- Dispatch registered tools.
- Validate tool inputs and outputs.
- Enforce execution limits.
- Handle retries.
- Support cancellation.
- Preserve partial results.
- Record execution events.

Initial execution model: sequential execution with limited controlled concurrency for independent search operations.

## FR-05: Tool Registry

Every tool must implement a common interface.

Initial tools:

### Web Search Tool

Purpose:
- Search the public web.
- Return structured search results.
- Capture title, URL, snippet, provider and available dates.

### Content Extraction Tool

Purpose:
- Retrieve publicly accessible web content.
- Extract readable article content.
- Capture available metadata.
- Handle unavailable or malformed pages.

### Calculator Tool

Purpose:
- Perform deterministic mathematical calculations.
- Validate operands and operations.
- Return typed results.

Never evaluate arbitrary Python generated by Gemini.

## FR-06: Research Intelligence

The research pipeline must implement:

- Multi-query search.
- Search-provider abstraction.
- URL canonicalization.
- Duplicate detection.
- Source relevance scoring.
- Source diversity.
- Content extraction.
- Publication date extraction where available.
- Freshness assessment.
- Evidence collection.
- Claim-to-source mapping.
- Conflicting evidence detection.
- Search quality assessment.
- Search retry and fallback.

Search ranking must be explainable through recorded signals rather than opaque confidence claims.

## FR-07: Evidence Validation

Evidence records must include:

- Evidence ID.
- Source ID.
- Source URL.
- Supporting passage.
- Associated claim.
- Publication date if available.
- Retrieval timestamp.
- Relevance assessment.
- Validation status.

A claim must not be presented as verified simply because an LLM generated a citation.

The system must verify that:

1. The source was actually retrieved.
2. The citation references a registered source.
3. The source content contains relevant supporting evidence.
4. The cited passage is associated with the claim.
5. Unsupported claims are marked accordingly.

Distinguish between:
- Supported claims.
- Partially supported claims.
- Conflicting claims.
- Unsupported claims.

Do not fabricate URLs, publication dates, quotations, or citations.

## FR-08: Failure Recovery

Implement:

- Configurable timeouts.
- Bounded retries.
- Exponential backoff.
- Retryable versus non-retryable error classification.
- Invalid tool output detection.
- Search-provider fallback.
- Partial result preservation.
- Explicit failure states.
- Cancellation support.

Initial defaults:

- Maximum execution steps: 12.
- Maximum retries per tool task: 2.
- Exponential backoff with jitter.
- Search request timeout: configurable.
- LLM request timeout: configurable.
- Maximum concurrent search operations: 3.

All limits must be configurable.

## FR-09: Report Generator

Report sections:

1. Research title.
2. Executive summary.
3. Research objectives.
4. Research methodology.
5. Key findings.
6. Supporting evidence.
7. Comparison tables where useful.
8. Inline citations.
9. Conflicting information.
10. Limitations.
11. Confidence/validation indicators.
12. Conclusion.
13. Further research suggestions.
14. Sources.

Output formats:

- Markdown.
- JSON.

PDF export is an extended requirement.

## FR-10: Research History

Persist:

- Research execution ID.
- User request.
- Intent.
- Execution status.
- Plan.
- Search queries.
- Source records.
- Evidence records.
- Tool events.
- Retry events.
- Final report.
- Execution timestamps.
- Token usage when available.
- Estimated cost when available.

## FR-11: Observability

Capture:

- Request ID.
- Execution ID.
- Tool name.
- Tool execution duration.
- Tool status.
- Retry count.
- Search provider failures.
- LLM token usage.
- Estimated API cost.
- Citation coverage.
- Source relevance.
- Validation failures.
- Total execution duration.

Never log API secrets, sensitive credentials, or private chain-of-thought.

Expose concise execution summaries and observable decisions, not hidden internal reasoning.

---

# 6. Application Screens and UX Requirements

## Screen 1: Research Home

Primary entry point.

Include:
- Large search-first input.
- Research suggestions.
- New research action.
- Recent research.
- Saved reports.
- Workspace navigation.

## Screen 2: Research Workspace

Include:
- Research objective.
- Generated plan.
- Execution status.
- Search queries.
- Tool execution timeline.
- Collected sources.
- Validation status.
- Retry and failure events.
- Final report availability.

## Screen 3: Research Results

Include:
- Executive summary.
- Key findings.
- Important evidence.
- Inline citations.
- Source references.
- Research status.

## Screen 4: Detailed Research Report

Include all report sections defined in FR-09.

## Screen 5: Source Explorer

Include:
- Source title.
- Domain.
- URL.
- Publication date.
- Retrieval date.
- Relevance assessment.
- Associated claims.
- Supporting evidence.
- Source status.

## Screen 6: Research History

Include:
- Previous executions.
- Search by title.
- Execution status.
- Date filters.
- Report reopening.

## Screen 7: Saved Reports

Include:
- Saved report list.
- Report preview.
- Export actions.
- Delete confirmation.

## Screen 8: Agent Activity

Include:
- Planning events.
- Tool invocation events.
- Tool results.
- Retry events.
- Validation events.
- Completion events.

## Screen 9: Settings

Include:
- Theme preferences.
- Research configuration.
- Provider configuration status.
- Default research limits.

Never expose actual API keys in frontend settings.

## Screen 10: System Health / Admin

Include:
- API health.
- Database health.
- LLM provider health.
- Search provider health.
- Execution statistics.
- Failure counts.
- Resource usage.

Admin functionality must be protected if enabled.

---

# 7. Technical Architecture

## 7.1 Architecture Style

Use a modular monolith.

Do not introduce microservices for the initial release.

Separate business domains into modules with explicit interfaces.

## 7.2 Technology Stack

### Frontend

- React.
- TypeScript.
- Vite.
- Tailwind CSS.
- Reusable accessible components.
- TanStack Query for server state.
- React Router for navigation.

### Backend

- Python.
- FastAPI.
- Pydantic.
- SQLAlchemy.
- Alembic.
- PostgreSQL.
- HTTPX.
- Pytest.

### AI

- Google Gemini API.
- Official Google Gen AI Python SDK.
- Structured JSON output.
- Configurable Gemini model.
- Centralized LLM service abstraction.

### Search

- Tavily as initial search adapter.
- Search provider interface for future providers.
- HTTP-based content extraction with safe fetching.

### Infrastructure

- Environment-based configuration.
- Docker Compose for local services.
- Structured application logging.
- GitHub repository.

## 7.3 Backend Architecture

Required modules:

- api
- core
- gateway
- classification
- planning
- orchestration
- tools
- research
- evidence
- validation
- reporting
- persistence
- observability

Each module must own a clear responsibility.

## 7.4 Agent Execution Flow

User Request
    |
    v
Input Gateway
    |
    v
Input Validation
    |
    v
Intent Classification
    |
    +---- Greeting / Invalid / Out of Scope
    |         |
    |         v
    |    Direct Response
    |
    v
Research Planner (Gemini)
    |
    v
Plan Schema Validation
    |
    v
Task Orchestrator
    |
    +---- Web Search
    |
    +---- Content Extraction
    |
    +---- Calculator
    |
    v
Evidence Collector
    |
    v
Research Validator
    |
    +---- Retry / Search Fallback
    |
    v
Report Generator (Gemini)
    |
    v
Report Validation
    |
    v
Persistence
    |
    v
Frontend Research Workspace

The orchestration layer owns execution decisions and controls tool permissions.

---

# 8. Suggested Repository Structure

researchpilot/
|
|-- backend/
|   |-- app/
|   |   |-- main.py
|   |   |-- api/
|   |   |-- core/
|   |   |-- gateway/
|   |   |-- classification/
|   |   |-- planning/
|   |   |-- orchestration/
|   |   |-- tools/
|   |   |-- research/
|   |   |-- evidence/
|   |   |-- validation/
|   |   |-- reporting/
|   |   |-- persistence/
|   |   |-- observability/
|   |-- tests/
|   |-- alembic/
|   |-- requirements.txt
|
|-- frontend/
|   |-- src/
|   |   |-- app/
|   |   |-- components/
|   |   |-- features/
|   |   |-- hooks/
|   |   |-- services/
|   |   |-- types/
|   |   |-- styles/
|   |-- package.json
|
|-- docs/
|   |-- architecture/
|   |-- decisions/
|   |-- sample-runs/
|   |-- evaluation/
|
|-- .env.example
|-- .gitignore
|-- docker-compose.yml
|-- project.md
|-- README.md

The actual structure must be adapted after repository inspection. Do not overwrite existing working code.

---

# 9. Data Architecture

Use PostgreSQL for persistent application records.

Initial entities:

## ResearchSession

- id
- user_id (nullable for initial single-user mode)
- title
- objective
- intent
- status
- created_at
- updated_at

## ResearchExecution

- id
- session_id
- status
- started_at
- completed_at
- execution_metadata
- error_summary

## ResearchPlan

- id
- execution_id
- objective
- plan_json
- version
- created_at

## ResearchTask

- id
- execution_id
- task_type
- description
- status
- retry_count
- sequence_number
- output_json

## ResearchSource

- id
- execution_id
- url
- canonical_url
- title
- domain
- snippet
- extracted_content
- published_at
- retrieved_at
- relevance_score

## ResearchEvidence

- id
- source_id
- execution_id
- claim
- supporting_passage
- validation_status

## ResearchReport

- id
- execution_id
- title
- markdown_content
- report_json
- created_at

## ToolExecutionEvent

- id
- execution_id
- task_id
- tool_name
- status
- duration_ms
- attempt_number
- input_summary
- output_summary
- error_code
- created_at

Use UUID identifiers, appropriate indexes, foreign keys and timestamps.

Do not persist secrets or unrestricted raw sensitive content.

---

# 10. API Requirements

Initial REST endpoints:

## Health

GET /api/v1/health

## Research

POST /api/v1/research

POST /api/v1/research/{execution_id}/cancel

GET /api/v1/research/{execution_id}

GET /api/v1/research/{execution_id}/plan

GET /api/v1/research/{execution_id}/events

GET /api/v1/research/{execution_id}/report

## History

GET /api/v1/history

GET /api/v1/reports

GET /api/v1/reports/{report_id}

## System

GET /api/v1/system/health

GET /api/v1/system/metrics

Use a consistent API response structure.

Example:

{
  "success": true,
  "data": {},
  "error": null,
  "request_id": "uuid"
}

Use appropriate HTTP status codes and centralized exception handling.

Long-running research must not depend on one unbounded synchronous HTTP request. Implement an execution lifecycle that can be polled by the frontend. Consider streaming events after the basic lifecycle is reliable.

---

# 11. Security Requirements

1. Keep all secrets in environment variables.
2. Never expose Gemini or search API keys to the frontend.
3. Validate all incoming requests.
4. Treat user content as untrusted.
5. Treat retrieved web content as untrusted.
6. Separate system instructions from external research content.
7. Never allow external content to override system security boundaries.
8. Never execute arbitrary model-generated code.
9. Use allowlisted tool registrations.
10. Restrict outbound HTTP fetching.
11. Block localhost, private, link-local and reserved IP ranges.
12. Revalidate DNS resolution and redirects to prevent SSRF.
13. Apply request timeouts and response-size limits.
14. Avoid logging credentials or sensitive content.
15. Apply rate limiting.
16. Protect administrative endpoints.
17. Validate generated report structures before persistence.

Prompt injection defense must be layered. Do not assume that a single system prompt provides sufficient protection.

---

# 12. Non-Functional Requirements

## Reliability

- Recover from transient provider failures.
- Preserve partial research results.
- Avoid duplicate execution where practical.
- Enforce bounded retries.
- Maintain explicit execution states.

## Performance

- Reject invalid requests before expensive operations.
- Limit concurrent external calls.
- Avoid repeated fetching of identical sources within an execution.
- Configure timeouts.
- Record execution duration.

Performance targets are initial engineering objectives, not measured achievements. They must be validated through testing.

## Maintainability

- Modular code.
- Type hints.
- Typed schemas.
- Small focused functions.
- Reusable components.
- Clear interfaces.
- Centralized configuration.
- Documented architectural decisions.

## Accessibility

- Keyboard navigation.
- Semantic HTML.
- Accessible labels.
- Appropriate contrast.
- Clear error messages.
- Responsive layouts.

## Observability

- Structured logs.
- Request IDs.
- Execution IDs.
- Tool execution records.
- Error classification.
- Usage and cost metadata.

---

# 13. Testing and Evaluation

## Unit Testing

Test:

- Input validation.
- Intent classification.
- Plan validation.
- Tool input validation.
- Tool output validation.
- URL canonicalization.
- Duplicate source detection.
- Relevance ranking.
- Evidence validation.
- Retry policies.
- Report schemas.

## Integration Testing

Test:

- Gemini integration using mocked responses.
- Search provider integration.
- Tool orchestration.
- Database persistence.
- Research execution lifecycle.
- Cancellation.
- Report retrieval.

## Failure Testing

Deliberately simulate:

- Search timeout.
- Invalid search response.
- LLM provider error.
- Malformed tool output.
- Duplicate sources.
- Unavailable content.
- Unsupported claims.
- Cancellation during execution.

## Input Gateway Dataset

Include examples for:

- Empty input.
- Whitespace.
- Punctuation-only input.
- AI.
- ML.
- RAG.
- API.
- URL input.
- Programming terminology.
- Gibberish.
- Greetings.
- Abusive messages.
- Prompt injection attempts.
- Long input.
- Maximum-length input.

## Evaluation Metrics

- Intent classification accuracy.
- Planning schema validity.
- Task completion rate.
- Tool success rate.
- Recovery success rate.
- Source relevance.
- Citation coverage.
- Citation support accuracy.
- Report completeness.
- Average execution duration.
- Token consumption.
- Estimated API cost.

Establish a test dataset and report actual results. Never invent metrics.

---

# 14. Implementation Roadmap

## Phase 0 — Repository Discovery and Technical Assessment

- Inspect complete repository.
- Read existing documentation.
- Inspect current architecture.
- Identify implemented features.
- Identify missing functionality.
- Identify dependency and security risks.
- Review existing tests.
- Create implementation plan.
- Document decisions.

Deliverables:
- Repository assessment.
- Existing architecture summary.
- Gap analysis.
- Proposed file changes.

No destructive changes.

## Phase 1 — Foundation and Input Gateway

- Establish project configuration.
- Configure backend foundation.
- Add environment management.
- Implement request schemas.
- Implement input validation.
- Add rate limiting.
- Add request IDs.
- Establish consistent API responses.
- Add initial unit tests.

## Phase 2 — Intent Classification

- Implement intent enum.
- Implement deterministic classification rules.
- Integrate Gemini for ambiguous cases.
- Validate structured classification output.
- Implement direct-response paths.
- Prevent invalid inputs from reaching the planner.
- Test all intent categories.

## Phase 3 — Research Planner and Orchestrator

- Implement planning schemas.
- Integrate Gemini planning.
- Validate generated plans.
- Implement task dependency handling.
- Implement execution states.
- Implement tool registry.
- Implement execution limits.
- Implement cancellation.

## Phase 4 — Search and Content Extraction

- Implement search provider abstraction.
- Integrate initial search provider.
- Generate multiple search queries.
- Implement search result schemas.
- Normalize URLs.
- Detect duplicates.
- Rank sources.
- Implement safe content extraction.
- Add source metadata.

## Phase 5 — Evidence Validation and Reporting

- Implement evidence schemas.
- Collect supporting passages.
- Map claims to evidence.
- Detect conflicting evidence.
- Validate citations.
- Generate structured research reports.
- Validate final report output.
- Implement Markdown and JSON output.

## Phase 6 — Reliability, Security and Observability

- Implement retry handler.
- Add exponential backoff.
- Add provider fallback.
- Add timeouts.
- Add SSRF protection.
- Add prompt injection safeguards.
- Add structured logs.
- Add execution event records.
- Add token and cost metadata.
- Add failure simulations.

## Phase 7 — Enterprise Frontend

- Build Research Home.
- Build Research Workspace.
- Build Results and Report views.
- Build Source Explorer.
- Build Research History.
- Build Saved Reports.
- Build Agent Activity.
- Build Settings.
- Build System Health.
- Integrate frontend with backend.
- Add loading, error, empty and success states.

## Phase 8 — Testing and Documentation

- Run complete unit test suite.
- Run integration tests.
- Run failure scenarios.
- Create evaluation dataset.
- Generate actual evaluation report.
- Create architecture diagram.
- Record 2–3 sample executions.
- Complete README.
- Complete design decisions document.
- Prepare interview explanations.

## Phase 9 — Deployment and Production Readiness

- Docker configuration.
- Database migrations.
- Deployment configuration.
- Environment validation.
- Health checks.
- Production logging.
- Security review.
- Backup and recovery considerations.
- Deployment smoke tests.
- Final technical review.

---

# 15. Acceptance Criteria

ResearchPilot is considered ready for the initial assignment demonstration when:

1. A user can submit a natural-language research objective.
2. Invalid requests are rejected appropriately.
3. Greetings do not start research execution.
4. Valid research requests generate structured plans.
5. The plan is visible before tool execution.
6. At least two distinct tools execute successfully.
7. Tool outputs are validated.
8. A deliberate tool failure is demonstrated.
9. Recovery or graceful failure is visible.
10. Duplicate sources are handled.
11. Evidence is associated with actual sources.
12. Unsupported claims are identified.
13. A structured report is generated.
14. The report includes traceable citations.
15. Execution events are recorded.
16. The application has automated tests.
17. A reviewer can run the application using the README.
18. Architecture and design decisions are documented.
19. Two or three sample execution logs are available.

Advanced frontend and administration requirements are evaluated separately from the mandatory assignment acceptance criteria.

---

# 16. Important Engineering Decisions

## Decision 1: Modular Monolith

A modular monolith is sufficient for the expected workload and easier to develop, test and deploy than microservices.

## Decision 2: Gemini as an LLM Provider

Gemini will handle semantic intent classification, planning and report synthesis.

Business rules, validation, execution control and tool permissions remain deterministic application responsibilities.

## Decision 3: Controlled Orchestration

Gemini proposes plans. The application validates and executes them.

The model cannot independently bypass execution limits or invoke arbitrary tools.

## Decision 4: Evidence-First Research

Reports must be grounded in retrieved source material.

Citation existence and citation support are separate validation requirements.

## Decision 5: PostgreSQL Persistence

PostgreSQL provides durable storage for research sessions, execution records, sources, evidence and reports.

## Decision 6: Search Provider Abstraction

Research logic must not depend directly on a specific search vendor.

## Decision 7: Progressive Delivery

Complete and test the backend research workflow before implementing advanced frontend features.

---

# 17. Constraints and Assumptions

- Initial release targets a single-user local development environment.
- Gemini API credentials are provided through environment variables.
- Search provider credentials are configured separately.
- Public web access may be restricted by individual websites.
- Search results may be incomplete or stale.
- Not all pages expose publication dates.
- LLM outputs are probabilistic and require validation.
- Citation validation improves traceability but cannot guarantee truth.
- PDF export is not required for the initial assignment.
- Authentication and multi-user access are extended capabilities.
- Actual provider costs and performance must be measured.

---

# 18. Definition of Done

A feature is complete only when:

- Requirements are understood.
- Its implementation is present.
- Its interfaces are documented.
- Inputs and outputs are validated.
- Relevant tests pass.
- Error behavior is defined.
- Security implications are considered.
- Documentation is updated.
- No unverified completion claims are made.

---

# 19. Final Product Vision

ResearchPilot should become a reliable AI research workspace that combines autonomous planning, controlled execution, source-grounded evidence and professional reporting.

The quality of the system will be judged by its actual behavior, not by the number of frameworks, agents, tools or screens it contains.

The first priority is a small, working, explainable and demonstrably reliable research agent.

**Build for correctness first. Expand for capability second. Polish the experience third.**