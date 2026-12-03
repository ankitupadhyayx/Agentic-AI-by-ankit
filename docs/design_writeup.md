# ResearchPilot — Design Decisions, Limitations & Reflections

**Project:** ResearchPilot (Autonomous Evidence-Grounded Research Agent)  
**Author:** Ankit Upadhyay  

---

## 1. Key Design Decisions

- **Python owns control flow; Gemini proposes structured data.**  
  Instead of giving an LLM an open-ended tool-calling loop, I separated planning (`ResearchPlanner` outputting typed JSON tasks) from execution (`TaskOrchestrator` running Kahn's topological sort, `ToolBudgetTracker` capped at 15 tool calls, and an allowlisted `ToolRegistry`). This prevents runaway loops, keeps task dependencies inspectable before any external call runs, and isolates math inside an AST-parsed `CalculatorTool` rather than running `eval()`.

- **Cheap deterministic guardrails before LLM spend.**  
  `InputValidator`, `GibberishDetector`, and deterministic rules block blank inputs, keyboard mash (`asdfghjkl`), underspecified single acronyms (`"AI"`), and prompt injections at `/gateway/validate` and `/research` before calling Gemini. Ambiguous prompts go to Gemini wrapped in `<untrusted_user_message>` tags, and Python's `ClassificationPolicy` enforces a `>= 0.80` confidence threshold before permitting research.

- **Verification gate over trusting generated footnotes.**  
  `EvidenceCollector` slices extracted text using exact `(char_start, char_end)` offsets and checks quotes verbatim against saved `ResearchSourceRecord` content. `ConflictDetector` normalizes units (`ms`/`s`, `MB`/`GB`) and keeps conflicting numbers side-by-side instead of smoothing them over. Before saving a report, `CitationValidator` checks every reference against persisted execution IDs and triggers at most one bounded repair pass—marking the run `PARTIAL` (`VALIDATION_FAILED`) if invalid references persist.

- **Modular monolith over premature microservices.**  
  Keeping the API, orchestrator, tools, evidence pipeline, and React workspace in one clean FastAPI + SQLAlchemy 2.x codebase (supporting PostgreSQL in production and zero-config SQLite locally) made end-to-end testing fast while preserving clear boundaries (`ExecutionPersistencePort`, `SearchProvider`, `LLMProvider`) if workers ever need to move out-of-process.

---

## 2. Current Limitations

- **Single-process execution and in-memory telemetry:**  
  `InProcessExecutionManager` runs workflows via `asyncio` tasks inside the API process, and `TieredRateLimiter` / `InMemoryMetricsRecorder` live in process memory. While database leases, heartbeats, and `ExecutionRecoveryService` salvage interrupted runs across restarts, horizontal multi-worker scaling requires externalizing state.

- **Static HTTP extraction misses JS-rendered or anti-bot pages:**  
  `SafeContentExtractor` uses `httpx` + `BeautifulSoup` with strict SSRF DNS pinning and decompression-bomb caps. That makes fetching fast and safe, but anti-bot responses (e.g., `403 Forbidden` observed on Medium during live testing) or client-side SPAs cannot be extracted without a sandboxed headless browser fetcher.

- **Tool derivations aren't indexed as citeable evidence records:**  
  `EvidenceCollector` currently grounds claims strictly against extracted `ResearchSourceRecord` passages. As seen in live runs, exact `CalculatorTool` outputs appear cleanly in the *Interpretation* section, yet any factual claim citing that computed number without a matching web passage is flagged `UNSUPPORTED` in evidence coverage.

- **HTTP polling instead of SSE streaming:**  
  The React workspace polls execution status and events every 2.5 seconds instead of using Server-Sent Events, trading sub-second streaming for simpler state recovery and pagination.

---

## 3. What I Would Do Differently With More Time

1. **Build a live evaluation suite earlier:** Most verification covers unit, security, and failure-injection integration tests (`324` backend tests + `17` frontend tests). With more time, I would add a 25–30 prompt benchmark measuring retrieval precision, conflict recall, and end-to-end latency on live queries.
2. **Externalize background workers and shared rate limits:** Move `InProcessExecutionManager` behind an ARQ/Celery + Redis queue and shared Redis rate limiter so concurrent multi-replica deployments work without sticky sessions.
3. **Unify tool provenance & search fallbacks:** Store deterministic `CalculatorTool` results as citeable internal artifacts in the evidence graph, and wire a secondary search adapter behind `SearchProvider` so upstream Tavily rate limits or sparse results automatically fall back cleanly.
