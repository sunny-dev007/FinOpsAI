# Developer Onboarding — Azure FinOps Scanner + Enterprise Agentic Platform

> **Read this first.** Canonical KT document for any AI developer or new engineer joining this codebase.
> Cross-checked against the rebuilt code-review-graph (176 files / 3,336 nodes / 21,322 edges / 14 communities / 483 flows).
> Last reviewed: 2026-06-29.

---

## 5-minute mental model

Two systems share one process. The **legacy platform** is a production Azure FinOps scanner: it crawls Azure APIs, normalises into Azure SQL, and exposes a FastAPI dashboard + CLI. The **Enterprise Agentic AI layer** (`agentic/`, Phases 1–8) sits on top: it ingests scan exports into Qdrant, classifies and relates resources in SQL, runs hybrid retrieval (vector + keyword + SQL + graph), routes queries through a Planner Agent that invokes MCP tools, and builds executive recommendations + continuous-intelligence snapshots. Every agentic phase is **feature-flagged off by default**; the legacy scanner behaves identically with the agentic layer disabled. The FinOps Chat panel has two stream endpoints — a legacy direct-LLM path and an agentic path that goes through the planner.

---

## Part A — Legacy platform (foundation)

### 1. Business purpose
A FinOps + cloud-cost visibility tool for Azure. Single user / small team operates it; multi-tenant browser isolation via cookies. **Live POC:** https://azfinops-scanner-app.azurewebsites.net. Primary users: FinOps analysts, solution architects, executive stakeholders consuming chart-rich chat answers.

### 2. Scanner pipeline (strict order)
Each step depends on rows written by the previous one. Configured in `main.py::_orchestrate` and `web/app.py::_run_scan_background`.

| Order | Step | Module | Azure API | Writes |
|---|---|---|---|---|
| 1 | inventory | `scanners/inventory.py::run_inventory_scan` | Resource Graph KQL | `resource_groups`, `resource_inventory` |
| 2 | metrics | `scanners/metrics.py::run_metrics_scan` | Azure Monitor (7d/30d/60d windows) | `resource_metrics` |
| 3 | costs | `scanners/costs.py::run_costs_scan` | Cost Management | `resource_costs` (INR + USD) |
| 4 | advisor | `scanners/advisor.py::run_advisor_scan` | Azure Advisor | `resource_recommendations` |
| 5 | export | `exporters/scan_report.py::generate_scan_report` | reads SQL only | `scan_exports/azure_context_latest.md`, `azure_data_latest.json`, `azure_signals_latest.json` |

The orchestrator is invoked from two places:
- **CLI**: `main.py::cmd_scan` → `_orchestrate(steps, subscription_override)`
- **Web**: `web/app.py::api_scan_start` → spawns `asyncio.create_task(_run_scan_background)` and streams progress over SSE on `/api/scan/stream` (300 ms ticks).

```mermaid
flowchart LR
    A[main.py / web/app.py] --> B[scanners/inventory.py]
    B --> C[scanners/metrics.py]
    C --> D[scanners/costs.py]
    D --> E[scanners/advisor.py]
    E --> F[exporters/scan_report.py]
    F -.AGENTIC_AUTO_INGEST_AFTER_SCAN.-> G[agentic/ingestion/pipeline.py]
    F -.KNOWLEDGE_AUTO_BUILD_AFTER_INGEST.-> H[agentic/knowledge/pipeline.py]
    F -.INTELLIGENCE_AUTO_CAPTURE_SNAPSHOT.-> I[agentic/intelligence/pipeline.py]
```

### 3. Database
SQLAlchemy 2.x async over **Azure SQL** (`mssql+aioodbc`, ODBC Driver 18). All scanner tables live in the `azscan` schema (configurable via `SQL_SCHEMA`). Engine + session factory in `db/connection.py`. ORM models in `db/models.py`.

**Legacy tables (6)** — in `db/models.py`:

| Table | Class | Conflict key | Purpose |
|---|---|---|---|
| `resource_groups` | `ResourceGroup` | `resource_group_id` | Every RG across selected subs |
| `resource_inventory` | `ResourceInventory` | `resource_id` | Every resource with full props |
| `resource_metrics` | `ResourceMetrics` | `(resource_id, metric_name, window_days, window_start)` | Time-windowed utilisation |
| `resource_costs` | `ResourceCosts` | `(resource_id, billing_month, meter_name)` | Monthly billing rows |
| `resource_recommendations` | `ResourceRecommendations` | `recommendation_id` | Advisor recs |
| `scan_report_index` | `ScanReportIndex` | `scan_id` | Lightweight Blob/AI Search pointer index |

Writes are MERGE-based (SQL Server) via `db/repository.py` and `db/sql_helpers.py::execute_sql`. Schema isolation via `db/schema.py::qualify("table_name")`.

### 4. Web app
FastAPI in `web/app.py` (~1,800 lines). Key behaviour:
- **Per-browser session isolation** — `web/browser_session.py` issues an HttpOnly cookie; every request resolves a `BrowserSession` via ContextVar (`web/app.py::browser_session_middleware`).
- **Auth flows** — `api_login_cli_start` (device-code via Azure Identity SDK MSAL), `api_login_sp` (service principal); session-scoped credentials in `web/azure_credentials.py`; persistence in `web/session_persistence.py` (survives App Service restarts).
- **Templates** — `web/templates/{login,subscriptions,scan,dashboard,metrics}.html` (Jinja2 + Tailwind).
- **Logout wipe** — `api_logout` truncates all 5 legacy tables so the next user starts clean.

### 5. AI Insights (legacy)
`exporters/ai_insights.py` (~700 lines). Three category-scoped surfaces: `cost`, `compliance_security`, `utilization`. Each receives **only its relevant signal slice** (no full estate dump → hallucination prevention). Routes: `/api/insights/overview`, `/api/insights/{category}/findings`, `/api/insights/{category}/analyze`, `/api/insights/chat`. Uses the same OpenAI / Azure OpenAI / Anthropic provider abstraction as the chat panel.

### 6. FinOps Chat (dual path)
Located in `web/routes/chat.py` (~1,000 lines), mounted via `app.include_router(finops_chat_router)`.

| Endpoint | Path | When to use |
|---|---|---|
| Legacy chat | `POST /api/chat/stream` | Direct multi-provider stream (Anthropic / Azure OpenAI / OpenAI) with the full scan-context payload pre-loaded |
| **Agentic chat** | `POST /api/finops-chat/agentic-stream` | Planner-routed: classify → MCP retrieval → compressed evidence → one LLM pass with rate-limit resilience |
| Status probe | `GET /api/finops-chat/agentic-status` | Returns whether agentic stack is enabled+configured |
| Providers list | `GET /api/finops-chat/providers` | Lists configured LLM providers |
| Scan-context shim | `GET /api/finops-chat/scan-context` | Slim context for the legacy panel |
| Export | `POST /api/finops-chat/export` + download | PDF / PPTX via reportlab + python-pptx |

**Frontend:** React island in `frontend/src/components/finops-chat/FinOpsChatPanel.jsx` (Vite + Recharts). Built artifacts ship under `web/static/finops-chat/`. Inline chart parsing in `parseSegments.js` interprets ```chart``` / ```kpi``` fences emitted by the LLM.

### 7. Deploy
Bash scripts in `deploy/`:
- `01-provision-infra.sh` — RG + Azure SQL + App Service (B1 Linux Python 3.12)
- `02-deploy-app.sh` — zip + `az webapp deploy`; auto-restart + health probe
- `03-sync-db-password.sh` — rotate SQL admin password
- `07-configure-blob-storage.sh`, `08-provision-ai-search.sh`, `09-configure-azure-openai.sh`, `10-configure-anthropic.sh` — provision optional integrations
- **`11-configure-agentic-poc.sh`** — single command that flips the entire agentic stack on for the App Service (see Part E)

App Service startup: `deploy/startup.sh` resolves Oryx app root, sets `PYTHONPATH`, installs `az` CLI on demand, then `uvicorn web.app:app`.

---

## Part B — Agentic phases (1–8)

The full phase map. Every phase is gated by a master flag plus a per-subsystem flag — both default off; ALL flipped on by `deploy/11-configure-agentic-poc.sh`.

### Phase 1 — Foundation
| Field | Content |
|---|---|
| Purpose | Feature flag plumbing, health & config endpoints, lazy-import discipline so heavy deps never load when off. |
| Modules | `agentic/__init__.py`, `agentic/config.py` (`FeatureStatus`, `qdrant_status()`, `embeddings_status()`, `mcp_status()`, `planner_status()`, `retrieval_status()`, `full_status()`), `agentic/routes.py` (`agentic_health`, `agentic_config`) |
| Endpoints | `GET /api/agentic/health`, `GET /api/agentic/config` |
| Feature flags | `AGENTIC_ENABLED`, `AGENTIC_AUTO_INGEST_AFTER_SCAN`, `KNOWLEDGE_AUTO_BUILD_AFTER_INGEST` |
| Inputs / Outputs | Reads settings; returns JSON status |
| Depends on | nothing |
| Tests | `tests/test_agentic_phase1.py` |
| Docs | `agentic/README.md` |

### Phase 2 — Ingestion (Markdown / JSON → Qdrant)
| Field | Content |
|---|---|
| Purpose | Parse scan exports, semantic chunk, enrich with metadata, embed, upsert to Qdrant. Auto-fires after each scan when flag is on. |
| Modules | `agentic/ingestion/parser.py`, `chunker.py`, `enricher.py`, `embedder.py` (Azure OpenAI / OpenAI / fastembed), `qdrant_store.py` (auto-recreates on dim mismatch), `pipeline.py::run_ingestion → IngestionResult` |
| Endpoints | `POST /api/agentic/ingest`, `GET /api/agentic/ingest/status` |
| Feature flags | `QDRANT_ENABLED`, `QDRANT_URL`, `QDRANT_API_KEY`, `QDRANT_COLLECTION`, `QDRANT_VECTOR_SIZE`, `EMBEDDINGS_PROVIDER`, `EMBEDDINGS_MODEL`, `AZURE_OPENAI_EMBEDDING_ENDPOINT` |
| Inputs / Outputs | Reads `scan_exports/azure_context_latest.md` + `azure_data_latest.json` + `azure_ai_analysis_latest.json` → writes Qdrant collection (payload v2 includes `enterprise_category`, `subscription_ids`, `resource_types`, `billing_months`, `signal_category`) |
| Depends on | Phase 1 + existing `scan_exports/` files |
| Tests | `tests/test_agentic_phase2.py` |
| Hook | `exporters/scan_report.py` calls `agentic.ingestion.pipeline.run_ingestion` when `AGENTIC_AUTO_INGEST_AFTER_SCAN=true` |

### Phase 3 — Enterprise Knowledge Layer (SQL graph + classifier + business metadata)
| Field | Content |
|---|---|
| Purpose | Classify chunks into 9 enterprise categories, extract resource graph edges, enrich with business metadata (criticality, owner, BU…), persist append-only history and structured recommendations. |
| Modules | `agentic/knowledge/{categories,classifier,relationships,business_metadata,recommendations,versions,models,store,pipeline}.py` |
| Endpoints | `GET /api/agentic/knowledge/categories`, `POST /api/agentic/knowledge/build`, `GET /api/agentic/knowledge/{status,relationships,recommendations,versions,versions/{rid}}` |
| Feature flags | uses `AGENTIC_ENABLED` only (no separate switch); built automatically post-ingest if `KNOWLEDGE_AUTO_BUILD_AFTER_INGEST=true` |
| Inputs / Outputs | Reads `resource_inventory`, `resource_costs`, `resource_recommendations` + signals JSON + AI analysis JSON → writes `azscan.resource_relationships`, `azscan.resource_history`, `azscan.enterprise_recommendations` |
| Depends on | Phase 1; the scanner having populated `resource_inventory` etc. |
| Tests | `tests/test_agentic_phase3.py` |
| Docs | `agentic/knowledge/README.md` |

### Phase 4 — Hybrid Retrieval Engine
| Field | Content |
|---|---|
| Purpose | Fuse 4 evidence legs (Qdrant vector, Azure AI Search keyword, Azure SQL, Knowledge Graph BFS) → RRF → optional cross-encoder rerank → context compression → optional LLM answer. Evidence-bounded. |
| Modules | `agentic/retrieval/{models,intent,filters,vector_search,keyword_search,sql_search,graph_search,hybrid,rrf,reranker,compressor,evidence,confidence,citations,prompt_builder,llm_answer,pipeline,metrics}.py` |
| Endpoints | `POST /api/agentic/retrieve`, `GET /api/agentic/retrieve/{status,health}` |
| Feature flags | `RETRIEVAL_ENABLED`, `RETRIEVAL_KEYWORD_ENABLED`, `RETRIEVAL_SQL_ENABLED`, `RETRIEVAL_GRAPH_ENABLED`, `RETRIEVAL_RERANK_ENABLED`, `RETRIEVAL_GENERATE_ANSWER_ENABLED`, `RETRIEVAL_LLM_PROVIDER`, `RETRIEVAL_RERANK_MODEL`, `RETRIEVAL_VECTOR_TOP_K=15`, `RETRIEVAL_KEYWORD_TOP_K=8`, `RETRIEVAL_SQL_TOP_K=10`, `RETRIEVAL_RERANK_TOP_N=12`, `RETRIEVAL_RRF_K=60`, `RETRIEVAL_MAX_CONTEXT_TOKENS=6000` |
| Inputs / Outputs | `RetrievalRequest(query, filters, top_k…)` → `RetrievalResult(hits, citations, confidence, evidence, prompt_context, answer)` |
| Depends on | Phases 1-3 (Knowledge Graph for graph leg; SQL for sql leg) |
| Tests | `tests/test_agentic_phase4.py` |
| Docs | `docs/RETRIEVAL_ENGINE.md` |

### Phase 5 — Planner Agent
| Field | Content |
|---|---|
| Purpose | Classify intent → build execution plan → run retrieval legs in parallel via the MCP gateway → merge + dedupe → optionally rerank + answer. Used by the Agentic Chat endpoint. |
| Modules | `agentic/planner/{models,classifier,capabilities,execution_plan,task_graph,coordinator,merge,metrics,pipeline,chat_routing}.py` |
| Endpoints | `POST /api/agentic/planner/run`, `POST /api/agentic/planner/plan`, `GET /api/agentic/planner/{domains,status,health,diagnostics}` |
| Feature flags | `PLANNER_ENABLED`, `PLANNER_DEFAULT_PROVIDER`, `PLANNER_MAX_PARALLEL_TASKS=8`, `PLANNER_SUBQUERY_ENABLED=true`, `PLANNER_MAX_SUBQUERIES`, `PLANNER_MAX_STEPS=6` |
| Inputs / Outputs | `PlannerRequest(query, subscription_ids, generate_answer, rerank, compress, top_k, max_context_tokens, chat_mode)` → `PlannerResult(classification, plan, hits, merged_evidence, confidence, warnings, answer?)` |
| Depends on | Phase 4 (retrieval legs as MCP tools), Phase 6 (gateway invoke) |
| Tests | `tests/test_agentic_phase5.py`, `tests/test_chat_routing.py` |
| Docs | `docs/PLANNER_AGENT.md` |

### Phase 6 — MCP Gateway
| Field | Content |
|---|---|
| Purpose | Generic tool invoke layer. Planner uses it for retrieval legs (`retrieval.vector`, `retrieval.keyword`, `retrieval.sql`, `retrieval.graph`); HTTP exposes it via `/api/agentic/mcp/invoke`. External adapters: filesystem, azure_sql, azure_cli, github. |
| Modules | `agentic/mcp/{gateway,registry,models,metrics,retrieval_tools}.py`, `agentic/mcp/adapters/{base,filesystem,azure_sql,github,azure_cli}.py` |
| Endpoints | `GET /api/agentic/mcp/tools`, `POST /api/agentic/mcp/invoke`, `GET /api/agentic/mcp/{status,health}` |
| Feature flags | `MCP_GATEWAY_ENABLED` (external adapters only; retrieval tools route even when off), `MCP_ENABLED_ADAPTERS`, `MCP_FILESYSTEM_ROOT`, `MCP_AZURE_CLI_ALLOWLIST`, `MCP_INVOKE_TIMEOUT_SECONDS=60`, `MCP_MAX_RETRIES=2`, `GITHUB_TOKEN`, `GITHUB_DEFAULT_REPO` |
| Inputs / Outputs | `ToolInvokeRequest(tool_name, args, timeout?)` → `ToolInvokeResult(status, output, metrics, error?)` |
| Depends on | Phases 1–4 |
| Tests | `tests/test_agentic_phase6.py` |
| Docs | `docs/MCP_GATEWAY.md` |

### Phase 7 — Recommendation Engine
| Field | Content |
|---|---|
| Purpose | Enrich Phase-3 recommendations with ROI, scoring, executive summaries, code examples. Can auto-attach to planner / retrieval results for chat answers. |
| Modules | `agentic/recommendations/{models,categories,enricher,roi,scoring,code_examples,executive,sources,pipeline,metrics}.py` |
| Endpoints | `POST /api/agentic/recommendations/generate`, `GET /api/agentic/recommendations[/{categories,executive-summary,status,health}]` |
| Feature flags | `RECOMMENDATIONS_ENABLED`, `RECOMMENDATIONS_MAX_PER_RUN=50`, `RECOMMENDATIONS_MIN_CONFIDENCE`, `RECOMMENDATIONS_INR_TO_USD`, `RECOMMENDATIONS_AUTO_ATTACH_PLANNER`, `RECOMMENDATIONS_AUTO_ATTACH_RETRIEVAL` |
| Inputs / Outputs | `RecommendationRequest` ← `enterprise_recommendations` SQL + retrieval/planner hits → `RecommendationResult(BusinessRecommendation[], ImpactAssessment, ExecutiveSummary, CodeExamples)` |
| Depends on | Phase 3 (SQL recs), Phase 4 (hits), Phase 5 (planner hits) |
| Tests | `tests/test_agentic_phase7.py` |
| Docs | `docs/RECOMMENDATION_ENGINE.md` |

### Phase 8 — Continuous Intelligence
| Field | Content |
|---|---|
| Purpose | Append-only scan snapshots, scan-to-scan delta engine, trend analytics, recommendation lifecycle (new → accepted → implemented → resolved), board-ready change narratives. |
| Modules | `agentic/intelligence/{models,snapshot,delta,trends,lifecycle,executive,domains,metrics,store,pipeline}.py` |
| Endpoints | `POST /api/agentic/intelligence/snapshots/capture`, `GET /api/agentic/intelligence/snapshots`, `POST /api/agentic/intelligence/compare`, `GET /api/agentic/intelligence/{trends,metrics/historical,lifecycle,status,health}`, `POST /api/agentic/intelligence/{lifecycle/update,executive-summary}` |
| Feature flags | `INTELLIGENCE_ENABLED`, `INTELLIGENCE_AUTO_CAPTURE_SNAPSHOT`, `INTELLIGENCE_TREND_MAX_SCANS` |
| Inputs / Outputs | Reads `resource_history` + `enterprise_recommendations`; writes new SQL tables `azscan.intelligence_scan_snapshots` and `azscan.recommendation_lifecycle_events` (DDL created lazily in `agentic/intelligence/store.py`) |
| Depends on | Phase 3 (history + recs tables) |
| Tests | `tests/test_agentic_phase8.py` |
| Docs | `docs/CONTINUOUS_INTELLIGENCE.md` |

---

## Part C — Critical execution flows

All traced via the rebuilt graph. File:function references are clickable.

### 1. Scan → report → optional auto-ingest → optional knowledge build → optional snapshot

```mermaid
sequenceDiagram
    actor U as User
    participant API as web/app.py::api_scan_start
    participant TASK as web/app.py::_run_scan_background
    participant SCAN as scanners/{inventory,metrics,costs,advisor}.py
    participant SQL as Azure SQL (azscan)
    participant REPORT as exporters/scan_report.py::generate_scan_report
    participant INGEST as agentic/ingestion/pipeline.py::run_ingestion
    participant Q as Qdrant
    participant KN as agentic/knowledge/pipeline.py::run_knowledge_pipeline
    participant SNAP as agentic/intelligence/pipeline.py::run_snapshot_capture

    U->>API: POST /api/scan/start
    API->>TASK: asyncio.create_task
    TASK->>SCAN: inventory → metrics → costs → advisor
    SCAN->>SQL: MERGE rows
    TASK->>REPORT: generate_scan_report(scan_id)
    REPORT->>REPORT: write scan_exports/*.md|*.json
    REPORT-->>INGEST: if AGENTIC_AUTO_INGEST_AFTER_SCAN
    INGEST->>Q: upsert v2-payload chunks
    INGEST-->>KN: if KNOWLEDGE_AUTO_BUILD_AFTER_INGEST
    KN->>SQL: write resource_relationships / resource_history / enterprise_recommendations
    KN-->>SNAP: if INTELLIGENCE_AUTO_CAPTURE_SNAPSHOT
    SNAP->>SQL: insert intelligence_scan_snapshots row
```

### 2. Manual ingest — `POST /api/agentic/ingest`
`agentic/routes.py::agentic_ingest` → `agentic/ingestion/pipeline.py::run_ingestion(scan_id, tenant_id, sources, replace_scan)` → `IngestionResult.to_dict()`. Body is optional; without `scan_id` it picks the latest from `scan_exports/`. Returns chunk counts per source, embeddings provider, qdrant upsert count.

### 3. Retrieval query — `POST /api/agentic/retrieve`
`agentic/routes.py::agentic_retrieve` → `agentic/retrieval/pipeline.py::run_retrieval(RetrievalRequest)` → fans out to `vector_search.run`, `keyword_search.run`, `sql_search.run`, `graph_search.run` → `rrf.reciprocal_rank_fusion` → optional `reranker.run` → `compressor.run` → `evidence.build` → `confidence.score` → optional `llm_answer.run`. Returns `RetrievalResult`. Chat path trims legs (vector-only for utilisation, vector+sql for cost, sql-only for inventory) — see `chat_routing.route_chat_query`.

### 4. Planner run — `POST /api/agentic/planner/run`
`agentic/routes.py::planner_run` → `agentic/planner/pipeline.py::run_planner(PlannerRequest)`:
1. `classifier.classify_request(query)` → `RequestClassification(domain, category_slug, confidence)`
2. `capabilities.select(classification)` → which legs to use
3. `execution_plan.build(...)` → `ExecutionPlan(PlanTask[])` with dependency edges
4. `coordinator.run(plan, handlers=_build_handlers(...))` — parallel via `asyncio.gather`, semaphore=`PLANNER_MAX_PARALLEL_TASKS`
5. Per-task handlers: `retrieve_leg`, `merge_task`, `rerank_task`, `build_context_task`, `validate_task`, `answer_task` (optional)
6. `merge.dedupe(hits)` + `prompt_builder.build` → `PlannerResult`

### 5. MCP invoke — `POST /api/agentic/mcp/invoke`
`agentic/routes.py::agentic_mcp_invoke` → `agentic/mcp/gateway.py::MCPGateway.invoke(ToolInvokeRequest)`:
- Look up tool in `ToolRegistry` (`agentic/mcp/registry.py`).
- Retrieval tools (`retrieval.*`) bind to `agentic/mcp/retrieval_tools.py::*` (always routable).
- External adapters (`fs.*`, `sql.*`, `gh.*`, `az.*`) require `MCP_GATEWAY_ENABLED=true` + adapter slug in `MCP_ENABLED_ADAPTERS`.
- Timeout `MCP_INVOKE_TIMEOUT_SECONDS`, retries `MCP_MAX_RETRIES`, metrics via `agentic/mcp/metrics.py`.

### 6. FinOps Chat agentic stream — `POST /api/finops-chat/agentic-stream` ⭐ demo path
`web/routes/chat.py::finops_agentic_stream` (SSE):

```mermaid
sequenceDiagram
    participant FE as React FinOpsChatPanel.jsx
    participant API as web/routes/chat.py::finops_agentic_stream
    participant CLS as agentic/planner/classifier.classify_request
    participant ROUTE as agentic/planner/chat_routing.route_chat_query
    participant PLAN as agentic/planner/pipeline.run_planner (chat_mode=True)
    participant MCP as agentic/mcp/gateway.invoke (per leg)
    participant LLM as Anthropic / Azure OpenAI

    FE->>API: POST messages + provider
    API->>CLS: classify(user_query)
    API->>ROUTE: route_chat_query(query, classification)
    Note over ROUTE: Intent → 1–2 legs<br/>cost→vector+sql, util→vector, inv→sql
    API-->>FE: SSE "routing" event
    API->>PLAN: PlannerRequest(chat_mode=True, …)
    PLAN->>MCP: parallel retrieval legs
    MCP-->>PLAN: hits
    PLAN-->>API: PlannerResult (hits, confidence, warnings)
    API-->>FE: SSE "tool_trace" + "tool_done"
    API-->>FE: SSE "meta" (hits, confidence)
    API->>LLM: _astream_with_resilience(messages, enhanced_system)
    LLM-->>API: token deltas
    API-->>FE: SSE content_block_delta (with embedded ```chart/kpi```)
    Note over API,LLM: On 429 → cross-provider fallback (Anthropic↔Azure)<br/>On final fail → _format_evidence_fallback
    API-->>FE: SSE "actions" + "tool_calls" + [DONE]
```

Key helpers:
- `_tool_trace_from_planner` — extracts per-leg latency/hit-count → UI tool ribbon
- `_planner_evidence_system` — fuses planner evidence into the system prompt (single LLM pass; no further tool calls)
- `_astream_with_resilience` — wraps `_stream_anthropic` / `_stream_openai` with 429 retry + cross-provider fallback
- `_format_evidence_fallback` — when LLM fully fails, formats hits into a Markdown answer so the user still gets value
- `_suggested_chat_actions` — generates follow-up action chips
- `chat_routing.route_chat_query` returns `ChatRoutePlan(query_pattern, route_reason, legs, rerank, top_k, max_context_tokens)`

### 7. Rate-limit resilience (`web/routes/chat.py`)
1. `_is_rate_limit_error(exc)` — detects 429 across providers
2. Retry with exponential backoff (Anthropic native retry + manual loop)
3. **Cross-provider fallback**: primary `azure_openai` 429 → secondary `anthropic` (or vice versa). Triggered only if a secondary is configured AND `pick_default_provider` returns one.
4. `_friendly_llm_error(exc, provider)` — UI-safe message (no raw stack traces)
5. **Evidence-only fallback**: if LLM dies after the planner phase succeeded, the user still receives `_format_evidence_fallback(result, user_query)` — a Markdown summary of top hits with citations.

---

## Part D — Data stores

| Store | Technology | What lives there | Key files |
|---|---|---|---|
| **Azure SQL** (`azscan` schema) | SQLAlchemy 2 async + aioodbc | All scanner + knowledge + intelligence rows | `db/{models,repository,connection,schema,sql_helpers}.py`, `agentic/knowledge/models.py`, `agentic/intelligence/store.py` |
| **Qdrant Cloud** | qdrant-client 1.12 + REST | Embedded scan-chunk vectors with v2 payload | `agentic/ingestion/qdrant_store.py`, `agentic/retrieval/vector_search.py` |
| **Azure Blob Storage** (optional) | azure-storage-blob | Scan-report archive (`azure_context_{scan_id}.md`) | `exporters/blob_storage.py` |
| **Azure AI Search** (optional, Free F0) | REST | Keyword-search index over blob reports | `integrations/azure_search.py`, `agentic/retrieval/keyword_search.py` |
| **Local filesystem** | files | `scan_exports/*.md|*.json` per scan + AI analysis cache | `exporters/scan_report.py`, `exporters/ai_analyst.py`, `exporters/ai_insights.py` |

### Full table catalogue (9 SQL tables)

| Schema.Table | Created by | Phase | Purpose |
|---|---|---|---|
| `azscan.resource_groups` | `db/models.py::ResourceGroup` | Legacy | RG metadata |
| `azscan.resource_inventory` | `db/models.py::ResourceInventory` | Legacy | Every resource + `raw_properties` JSON |
| `azscan.resource_metrics` | `db/models.py::ResourceMetrics` | Legacy | Time-windowed utilisation |
| `azscan.resource_costs` | `db/models.py::ResourceCosts` | Legacy | INR/USD billing rows |
| `azscan.resource_recommendations` | `db/models.py::ResourceRecommendations` | Legacy | Azure Advisor recs |
| `azscan.scan_report_index` | `db/models.py::ScanReportIndex` | Legacy | Blob/AI Search pointer |
| `azscan.resource_relationships` | `agentic/knowledge/models.py::ResourceRelationship` | Phase 3 | Directed edges (CONTAINS, USES_NIC, HAS_DISK, …) |
| `azscan.resource_history` | `agentic/knowledge/models.py::ResourceHistory` | Phase 3 | Append-only per-scan snapshot |
| `azscan.enterprise_recommendations` | `agentic/knowledge/models.py::EnterpriseRecommendationRow` | Phase 3 | Structured 11-dim recommendations |
| `azscan.intelligence_scan_snapshots` | `agentic/intelligence/store.py` (CREATE TABLE IF NOT EXISTS) | Phase 8 | Per-scan rollup metrics |
| `azscan.recommendation_lifecycle_events` | `agentic/intelligence/store.py` | Phase 8 | new → accepted → implemented → resolved transitions |

---

## Part E — Configuration & ops

### All agentic-related settings (from `config/settings.py`)

```
# Master + auto-hooks
AGENTIC_ENABLED=false
AGENTIC_AUTO_INGEST_AFTER_SCAN=false
KNOWLEDGE_AUTO_BUILD_AFTER_INGEST=false

# Qdrant (Phase 2)
QDRANT_ENABLED=false
QDRANT_URL=
QDRANT_API_KEY=
QDRANT_COLLECTION=finops_scan_reports
QDRANT_VECTOR_SIZE=1536           # auto-recreate on mismatch
QDRANT_DISTANCE=Cosine

# Embeddings (Phase 2)
EMBEDDINGS_PROVIDER=auto          # auto | azure_openai | openai | fastembed
EMBEDDINGS_MODEL=text-embedding-3-small
AZURE_OPENAI_EMBEDDING_ENDPOINT=

# MCP Gateway (Phase 6)
MCP_GATEWAY_ENABLED=false
MCP_ENABLED_ADAPTERS=filesystem,azure_sql,github,azure_cli
MCP_FILESYSTEM_ROOT=scan_exports
MCP_AZURE_CLI_ALLOWLIST=account,group,resource,monitor,storage,sql,advisor
MCP_INVOKE_TIMEOUT_SECONDS=60
MCP_MAX_RETRIES=2
GITHUB_TOKEN=
GITHUB_DEFAULT_REPO=

# Planner (Phase 5)
PLANNER_ENABLED=false
PLANNER_DEFAULT_PROVIDER=azure_openai
PLANNER_MAX_PARALLEL_TASKS=8
PLANNER_SUBQUERY_ENABLED=true
PLANNER_MAX_SUBQUERIES=4
PLANNER_MAX_STEPS=6

# Retrieval (Phase 4)
RETRIEVAL_ENABLED=false
RETRIEVAL_KEYWORD_ENABLED=true
RETRIEVAL_SQL_ENABLED=true
RETRIEVAL_GRAPH_ENABLED=true
RETRIEVAL_RERANK_ENABLED=true
RETRIEVAL_GENERATE_ANSWER_ENABLED=false
RETRIEVAL_LLM_PROVIDER=azure_openai
RETRIEVAL_VECTOR_TOP_K=15
RETRIEVAL_KEYWORD_TOP_K=8
RETRIEVAL_SQL_TOP_K=10
RETRIEVAL_RERANK_TOP_N=12
RETRIEVAL_RRF_K=60
RETRIEVAL_MAX_CONTEXT_TOKENS=6000
RETRIEVAL_RERANK_MODEL=

# Recommendations (Phase 7)
RECOMMENDATIONS_ENABLED=false
RECOMMENDATIONS_MAX_PER_RUN=50
RECOMMENDATIONS_MIN_CONFIDENCE=0.5
RECOMMENDATIONS_INR_TO_USD=0.012
RECOMMENDATIONS_AUTO_ATTACH_PLANNER=false
RECOMMENDATIONS_AUTO_ATTACH_RETRIEVAL=false

# Intelligence (Phase 8)
INTELLIGENCE_ENABLED=false
INTELLIGENCE_AUTO_CAPTURE_SNAPSHOT=false
INTELLIGENCE_TREND_MAX_SCANS=30
```

### POC env — `deploy/11-configure-agentic-poc.sh`
One script flips ALL the master switches + secondary switches above to production POC values. It reads `QDRANT_URL`, `QDRANT_API_KEY`, `ANTHROPIC_API_KEY` from `.env` and pushes them as App Service settings. **Defaults to `EMBEDDINGS_PROVIDER=fastembed`** because POC accounts typically lack a dedicated Azure OpenAI embeddings deployment.

### Verification — curl recipes

```bash
BASE="https://azfinops-scanner-app.azurewebsites.net"     # or http://localhost:8080

# 1. Master readiness
curl -s $BASE/api/agentic/health | jq

# 2. Phase 2 — manual ingest
curl -s -X POST $BASE/api/agentic/ingest -H "Content-Type: application/json" -d '{}' | jq
curl -s $BASE/api/agentic/ingest/status | jq

# 3. Phase 3 — knowledge graph
curl -s $BASE/api/agentic/knowledge/categories | jq
curl -s "$BASE/api/agentic/knowledge/relationships?rel_type=CONTAINS&limit=5" | jq
curl -s "$BASE/api/agentic/knowledge/recommendations?priority=P1&limit=5" | jq

# 4. Phase 4 — retrieval
curl -s -X POST $BASE/api/agentic/retrieve \
  -H "Content-Type: application/json" \
  -d '{"query":"which VMs are underutilised?","top_k":10}' | jq

# 5. Phase 5 — planner
curl -s -X POST $BASE/api/agentic/planner/run \
  -H "Content-Type: application/json" \
  -d '{"query":"top cost drivers this month"}' | jq

# 6. Phase 6 — MCP tools
curl -s $BASE/api/agentic/mcp/tools | jq '.[] | .name'

# 7. Phase 7 — recommendations
curl -s "$BASE/api/agentic/recommendations?priority=P0&limit=5" | jq

# 8. Phase 8 — intelligence
curl -s $BASE/api/agentic/intelligence/snapshots | jq
curl -s "$BASE/api/agentic/intelligence/trends?metric=total_savings" | jq
```

### Test commands

```bash
# Phase coverage
.venv/bin/pytest tests/test_agentic_phase1.py \
                 tests/test_agentic_phase2.py \
                 tests/test_agentic_phase3.py \
                 tests/test_agentic_phase4.py \
                 tests/test_agentic_phase5.py \
                 tests/test_agentic_phase6.py \
                 tests/test_agentic_phase7.py \
                 tests/test_agentic_phase8.py \
                 tests/test_chat_routing.py -v

# Full repo
.venv/bin/pytest tests/ -q

# Live diagnostics (no test runner)
.venv/bin/python -c "
import asyncio
from agentic.config import full_status; import json
print(json.dumps(full_status(), indent=2))
"
```

---

## Common pitfalls (top 5)

1. **`Event loop is closed`** on CLI shutdown — `close_db()` MUST be awaited inside the same `asyncio.run()` that opened the engine. Already handled in `main.py::_orchestrate` and `web/app.py` shutdown hook. Don't add a finally-block `asyncio.run(close_db())` outside.
2. **Credential cache leakage** — `utils/auth.py::get_credential` is `lru_cache`'d. Login/logout MUST call `.cache_clear()` on both `get_credential` and `get_async_credential` (already done in `_process_login_result` and `api_logout`). If you change providers mid-session, expect 401s until you clear it.
3. **Phase-2 ingest "0 chunks" silent failure** — historically caused by a duplicate `get_settings` import shadowing the function. The fix lives in `agentic/ingestion/pipeline.py`. If a fresh ingestion run reports `chunks_total=0` but the scan exports exist, suspect a shadow-import or stale module cache.
4. **OpenAI / Azure OpenAI 429s** — POC keys hit quota fast. `web/routes/chat.py::_astream_with_resilience` retries + cross-provider falls back; `agentic/ingestion/embedder.py` falls back to `fastembed` if the provider is misconfigured. If everything still 429s, switch `EMBEDDINGS_PROVIDER=fastembed` and `PLANNER_DEFAULT_PROVIDER=anthropic`.
5. **Chat path confusion — legacy vs agentic** — `/api/chat/stream` is the OLD direct-LLM path with the full scan context pre-loaded (fat payload, no planner). `/api/finops-chat/agentic-stream` is the NEW agentic path with planner + MCP + evidence compression. The frontend picks one based on `/api/finops-chat/agentic-status`. When debugging chat issues, FIRST confirm which path is firing by looking for `finops_chat.agentic_stream_start` vs `finops_chat.stream_start` in logs.

---

## Where to start coding (recommended reading order)

1. **`agentic/README.md`** — phase map authority (3 minutes)
2. **`agentic/config.py`** — every flag in one screen (5 minutes)
3. **`agentic/routes.py`** — every agentic API endpoint (10 minutes)
4. **`web/routes/chat.py`** — the demo path (`finops_agentic_stream`) (15 minutes)
5. **`agentic/planner/pipeline.py`** + **`chat_routing.py`** — how queries become tool calls (20 minutes)
6. **`agentic/retrieval/pipeline.py`** + **`hybrid.py`** + **`rrf.py`** — how 4 legs become one ranked list (20 minutes)
7. **`agentic/knowledge/pipeline.py`** + **`models.py`** — how scans become a queryable graph (15 minutes)
8. **`exporters/scan_report.py`** — where Phase-2/3/8 auto-hooks fire (10 minutes)
9. **`docs/RETRIEVAL_ENGINE.md`**, **`PLANNER_AGENT.md`**, **`MCP_GATEWAY.md`** — deep dives when stuck on a specific phase

Total ramp time for a senior engineer to make a non-trivial change: **~2 hours**.

---

*Cross-referenced against rebuilt code-review-graph: 176 files, 3,336 nodes, 21,322 edges, 14 communities, 483 flows. For graph queries use the `code-review-graph` MCP tools (`semantic_search_nodes_tool`, `query_graph_tool`, `get_flow_tool`).*
