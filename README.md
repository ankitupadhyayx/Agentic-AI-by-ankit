# ResearchPilot

**Autonomous Evidence-Grounded Research Agent** built with **FastAPI**, **Google Gemini (`google-genai`)**, **Tavily Search**, **SQLAlchemy 2.x + Alembic**, and **React 18 / TypeScript / Tailwind CSS**.

ResearchPilot turns natural-language research objectives into structured, citation-verified Markdown and JSON reports. Rather than forwarding prompts straight to an LLM, Python deterministically owns input validation, intent gating, DAG plan verification, tool allowlisting, retries, failure isolation, and citation verification—while Gemini handles semantic classification, task decomposition, claim extraction, and synthesis.

---

## Architecture & Control Flow

![ResearchPilot Architecture & Control Flow](docs/architecture_diagram.png)

### How an Execution Flows End-to-End

1. **Input Validation & Hybrid Intent Gate (`app/gateway/`, `app/classification/`):**
   Every message first passes through `InputValidator`, `GibberishDetector`, and `TieredRateLimiter`. Deterministic rules immediately intercept greetings, underspecified single acronyms (e.g., `"AI"`), keyboard mash (`"asdfghjkl"`), abuse, and prompt injections at **zero LLM cost**. Ambiguous inputs go to Gemini wrapped in `<untrusted_user_message>` delimiters under `ClassificationPolicy`, allowing research only when `intent == RESEARCH` and `confidence >= 0.80`.
2. **Structured DAG Planning (`app/planning/`):**
   `ResearchPlanner` shares only allowlisted tool capability metadata with Gemini (`temperature=0.0`) to produce a typed `ResearchPlan`. `TaskDependencyGraph` validates the plan with **Kahn's topological sort** (rejecting cycles, self-dependencies, unknown tools, and exceeding `MAX_TASKS_PER_PLAN=10`, depth `6`, or `MAX_TOTAL_TOOL_CALLS=15`) before any tool runs. Plans are persisted and inspectable via `GET /api/v1/research/{execution_id}/plan`.
3. **Controlled Task Orchestration & Fault Recovery (`app/orchestration/`):**
   `TaskOrchestrator` manages explicit execution/task state machines, worker leases with periodic heartbeats, bounded concurrency (`Semaphore(3)`), and cooperative cancellation (`POST /api/v1/research/{execution_id}/cancel`). Transient tool errors (`TOOL_TIMEOUT`, upstream `429`/`5xx`) trigger bounded retries with exponential backoff, while exhausted failures isolate downstream tasks via `DependencyFailurePolicy.BLOCK_DEPENDENTS` so independent branches still finish cleanly (`PARTIAL`).
4. **Three Allowlisted Tools (`app/tools/`):**
   - `web_search` (`WebSearchTool` → `MultiQuerySearchService` → `TavilySearchProvider`): Runs up to 5 deduplicated queries, isolates partial query failures, strips tracking parameters via `URLCanonicalizer`, merges duplicates (`SourceDeduplicator`), and scores sources across 4 explainable signals (`relevance 0.45`, `freshness 0.20`, `quality 0.20`, `diversity 0.15`).
   - `content_extract` (`ContentExtractionTool` → `SafeContentExtractor`): Treats fetched URLs as untrusted—enforcing `SSRFURLValidator` (blocking localhost, private, link-local, and CGNAT IPs), fail-closed `SafeDNSResolver`, `PinnedAsyncHTTPTransport` (preventing DNS rebinding), manual redirect hops (`<= 3`, no HTTPS→HTTP downgrade), decompression-bomb size caps, and `BeautifulSoup` sanitization.
   - `calculator` (`CalculatorTool`): Evaluates mathematical expressions strictly via `ast.parse(..., mode="eval")` with AST depth, node count, exponent (`1000`), and magnitude (`1e15`) bounds—never calling `eval()` or `exec()`.
5. **Evidence Provenance, Conflict Detection & Citation Gate (`app/evidence/`):**
   `EvidenceCollector` extracts passages with exact `(char_start, char_end)` character offsets and verifies every quote verbatim against saved `extracted_text`. `ClaimEvidenceMapper` blocks unknown or cross-execution references. `ConflictDetector` normalizes units (`ms` ↔ `s`, `MB` ↔ `GB`, `%`) and preserves contradictory numbers side-by-side instead of hiding disagreements. `CitationValidator` verifies every reference in the synthesized report and triggers at most one bounded repair pass (`REPORT_MAX_REPAIR_ATTEMPTS=1`), marking runs `PARTIAL` (`VALIDATION_FAILED`) if invalid references persist.
6. **Full-Stack Research Workspace (`frontend/`):**
   11 lazy-loaded React 18 routes featuring bilingual English / Hindi (`EN` / `हिन्दी`) switching, time-aware `Sun / Moon / Auto (06:00–18:00)` theming, WCAG 2.2 AA landmarks, live workspace polling (`2.5s`), an interactive Citation Provenance Drawer, Source/Evidence/Claims explorers, paginated History & Saved Reports, and System Health diagnostics.

---

## Deliverables & Documentation

| Deliverable | Description | Link |
|---|---|---|
| **Architecture Diagram** | High-resolution component & control-flow diagram | [docs/architecture_diagram.png](docs/architecture_diagram.png) |
| **Sample Run Transcripts** | 3 real backend runs (Live Gemini+Tavily run, Timeout Retry + SSRF Recovery run, Gateway Guardrails + Conflict + Citation Repair run) | [Markdown](docs/sample_run_transcripts.md) · [PDF](docs/sample_run_transcripts.pdf) |
| **1-Page Design Write-up** | Design decisions, honest limitations, and next improvements | [Markdown](docs/design_writeup.md) · [PDF](docs/design_writeup.pdf) |
| **Engineering Spec** | Full PRD, data entities, and security boundaries | [project.md](project.md) |

---

## Quick Start (Setup & Run Instructions)

### Prerequisites
- **Python 3.11+** (tested on Python 3.12)
- **Node.js 20+** and `npm`
- **Optional:** PostgreSQL 15+ (SQLite works out of the box for local runs and tests), plus **Gemini** and **Tavily** API keys for live runs.

### Option A — Quick Offline Demo (Zero API Keys or Database Required)

Run the entire React workspace + FastAPI orchestrator + SQLite backend locally using the included deterministic backend server (`frontend/tests/e2e/e2e_backend_server.py`):

```powershell
# 1. Create Python environment & install backend dependencies
python -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt

# 2. Start the deterministic FastAPI + SQLite backend on port 8000
backend\.venv\Scripts\python.exe frontend\tests\e2e\e2e_backend_server.py --host 127.0.0.1 --port 8000
```

In a second terminal, launch the React frontend:

```powershell
cd frontend
npm install
npm run dev
```

Open **`http://127.0.0.1:5173`** in your browser to submit queries, watch live DAG task progress, inspect sources/evidence/conflicts, and verify interactive citations.

---

### Option B — Full Live Stack (Gemini + Tavily + PostgreSQL or SQLite)

1. **Configure Environment Variables:**
   Copy `.env.example` to `backend/.env` (never commit `.env` files) and set your credentials:
   ```env
   GEMINI_ENABLED=true
   GEMINI_API_KEY=your-gemini-api-key
   GEMINI_MODEL=gemini-2.5-flash

   TAVILY_ENABLED=true
   TAVILY_API_KEY=your-tavily-api-key

   # Use PostgreSQL or local SQLite (e.g. sqlite+pysqlite:///./researchpilot.db)
   DATABASE_URL=sqlite+pysqlite:///./researchpilot.db
   ```
   *(Optional: copy `frontend/.env.example` to `frontend/.env` if changing `VITE_API_BASE_URL`; by default Vite proxies `/api` to `http://127.0.0.1:8000`.)*

2. **Install Dependencies & Apply Alembic Migrations:**
   ```powershell
   python -m venv backend\.venv
   backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt

   cd backend
   .\.venv\Scripts\python.exe -m alembic upgrade head
   ```

3. **Start Backend & Frontend Servers:**
   ```powershell
   # Terminal 1 (from backend/)
   .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

   # Terminal 2 (from frontend/)
   npm install
   npm run dev
   ```
   - Backend API & Swagger UI (dev mode): `http://127.0.0.1:8000/docs`
   - Frontend Workspace: `http://127.0.0.1:5173`

---

## Automated Testing & Verification

All core unit, security, persistence, failure-injection, and frontend tests run **100% offline** with zero external API keys required:

```powershell
# Backend unit, security, SSRF, Alembic, orchestration & API integration tests
backend\.venv\Scripts\python.exe -m pytest backend\tests -v
# Observed: 324 passed, 2 skipped (live Gemini & live PostgreSQL smoke tests opt-in)

# Frontend lint, TypeScript production build, and Vitest UI/API integration tests
cd frontend
npm run lint
npm run build
npm test
# Observed: ESLint 0 errors, Vite build green, 3 test files / 17 tests passed
```

### Opt-In Live & End-to-End Tests

```powershell
# Live Gemini classification smoke test (requires GEMINI_API_KEY & GEMINI_MODEL in backend/.env)
cd backend
$env:RUN_LIVE_GEMINI_TESTS="1"
.\.venv\Scripts\python.exe -m pytest tests/integration/test_gemini_smoke.py -v

# Live PostgreSQL migration & pooling test
$env:RUN_LIVE_POSTGRES_TESTS="1"
$env:TEST_DATABASE_URL="postgresql+psycopg://user:pass@localhost:5432/researchpilot"
.\.venv\Scripts\python.exe -m pytest tests/integration/test_postgres_live.py -v
```

---

## API Reference (`/api/v1`)

| Method & Path | Purpose |
|---|---|
| `GET /health`, `/health/live`, `/health/ready` | Service health, liveness, and timeout-bounded DB + provider readiness |
| `POST /auth/token` | Issues signed expiring HMAC-SHA256 Bearer session tokens |
| `POST /gateway/validate`, `GET /gateway/limits` | Pre-flight input classification check & public runtime limits/capabilities |
| `POST /research` | Validates objective, checks `Idempotency-Key`, schedules DAG execution (`202 Accepted`) |
| `GET /research`, `GET /history` | Paginated, searchable, caller-scoped execution history |
| `GET /research/{execution_id}` | Execution state, progress summary, stage, and task breakdown |
| `GET /research/{execution_id}/plan` | Visible planning trace (`ResearchPlan` + task dependencies & results) |
| `GET /research/{execution_id}/events` | Chronological tool & lifecycle audit log (`limit`, `offset`) |
| `GET /research/{execution_id}/sources`, `/sources/{source_id}` | Ranked sources with score breakdown & cleaned extracted text |
| `GET /research/{execution_id}/evidence`, `/claims`, `/conflicts` | Offset-verified passages, mapped claims, and preserved contradictions |
| `POST /research/{execution_id}/report`, `GET .../report` | Idempotent report generation/regeneration & citation validation summary |
| `GET /reports`, `GET /reports/{report_id}` | Caller-scoped saved reports library |
| `POST /research/{execution_id}/cancel` | Cooperative execution cancellation |
| `GET /system/metrics`, `/system/diagnostics` | Operator-protected (`X-API-Key` / operator token) metrics, DB pool & spans |

---

## Repository Structure

```text
├── backend/
│   ├── alembic/                    # Migrations 0001–0004 (executions, sources, evidence/reports, reliability)
│   ├── app/
│   │   ├── api/                    # FastAPI routes, dependencies, request schemas
│   │   ├── classification/         # Hybrid deterministic + Gemini classifier & policy
│   │   ├── core/                   # Pydantic settings, HMAC auth, redacted JSON logging
│   │   ├── evidence/               # Collector, claim extractor/mapper, conflict detector, citation gate, synthesizer
│   │   ├── extraction/             # SSRF URL validator, DNS pinning, redirect policy, HTML parser
│   │   ├── gateway/                # InputValidator, GibberishDetector, TieredRateLimiter
│   │   ├── llm/                    # LLMProvider interface & google-genai adapter
│   │   ├── middleware/             # RequestID + W3C traceparent, body size, content-type, security headers
│   │   ├── observability/          # InMemoryMetricsRecorder & contextvars tracing
│   │   ├── orchestration/          # State machines, scheduler, TaskOrchestrator, recovery & drain
│   │   ├── persistence/            # SQLAlchemy 2.x models, repositories, idempotency ledger, events
│   │   ├── planning/               # ResearchPlanner, PlanValidator, Kahn's TaskDependencyGraph
│   │   ├── search/                 # TavilySearchProvider, URLCanonicalizer, SourceDeduplicator, SourceRanker
│   │   └── tools/                  # BaseTool, ToolRegistry, WebSearchTool, ContentExtractionTool, CalculatorTool
│   ├── tests/                      # Unit & integration tests (324 offline tests + opt-in live smoke tests)
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── app/                    # Router, lazy routes, React Query setup
│   │   ├── components/             # Layout shell, Sun/Moon/Auto & EN/HI switchers, SafeMarkdown, UI primitives
│   │   ├── features/               # 11 screens (Home, Workspace, Results, Report, Sources, Evidence, Claims, History, Reports, Settings, Health)
│   │   ├── hooks/                  # TanStack Query hooks
│   │   ├── lib/                    # Theme engine, i18n dictionary, session auth, URL sanitization
│   │   ├── services/               # Typed API client with Idempotency-Key & X-Request-ID
│   │   └── test/                   # Vitest unit, accessibility & API integration tests
│   └── tests/e2e/                  # Playwright workflow test & deterministic local FastAPI harness
├── docs/
│   ├── architecture_diagram.png    # System architecture & control-flow diagram
│   ├── sample_run_transcripts.md   # 3 real run transcripts (Live, Failure Recovery, Guardrails & Conflicts)
│   ├── sample_run_transcripts.pdf  # Formatted PDF of all 3 sample transcripts
│   ├── design_writeup.md           # 1-page design decisions, limitations & future improvements
│   └── design_writeup.pdf          # Single-page PDF write-up
├── .env.example                    # Non-secret environment variable template
├── .gitignore
└── project.md                      # Product requirements & engineering specification
```
