# `agentic/` — Enterprise Agentic AI Layer

> **Status:** Phases 1 + 2 complete. Phases 3-6 land incrementally.
> **Default state:** OFF. Every subsystem is feature-flagged via `config/settings.py`.
> **Backward compatibility contract:** existing scanner, dashboard, AI Insights, FinOps Chat behave **exactly as before** until you opt in.

---

## Package Map

```
agentic/
├── __init__.py            Package version + module docstring
├── config.py              Feature-flag readiness helpers (single source of truth)
├── routes.py              FastAPI router → /api/agentic/*
├── README.md              This file
│
├── ingestion/             Phase 2 — parse → chunk → enrich → embed → upsert to Qdrant
├── retrieval/             Phase 3 — vector + keyword + RRF + rerank + compression
├── mcp/                   Phase 4 — MCP Gateway abstraction
│   └── adapters/          Filesystem, Azure SQL, GitHub, Azure CLI
└── planner/               Phase 5 — LLM-driven tool selection + execution loop
```

## Phase 1 Deliverables (this commit)

| Item | Location |
|---|---|
| Master kill-switch | `AGENTIC_ENABLED` in `config/settings.py` |
| Feature flags | `QDRANT_ENABLED`, `MCP_GATEWAY_ENABLED`, `PLANNER_ENABLED`, `AGENTIC_AUTO_INGEST_AFTER_SCAN` |
| Readiness API | `GET /api/agentic/health` |
| Sanitised config view | `GET /api/agentic/config` |
| Phase 2-5 endpoint stubs | All return `501 Not Implemented` (or `503 disabled`) |
| Dependencies | `qdrant-client`, `tiktoken` added to `requirements.txt` |
| Documentation | This README + `ENTERPRISE_ARCHITECTURE.md` update (pending) |

## Backward Compatibility

- Importing `agentic.routes` has **zero side effects** — no network calls, no DB connections.
- Heavy dependencies (`qdrant-client`, `tiktoken`, `PyGithub`, `fastembed`) are imported **lazily inside route handlers**, only when the relevant flag is enabled.
- Every `/api/agentic/*` endpoint returns **503 + JSON payload** when its subsystem is disabled, never 500.
- The existing `web/app.py` got **one additive import + one `include_router` call** at the top. No existing route or middleware was touched.

## Quick Verification (run AFTER deploying Phase 1)

```bash
# Server should start identically. Hit the new endpoints:
curl http://localhost:8080/api/agentic/health | jq
# Expected: { "agentic_enabled": false, "subsystems": { ... all disabled ... } }

curl http://localhost:8080/api/agentic/config | jq
# Expected: sanitised config, no secrets

curl -X POST http://localhost:8080/api/agentic/ingest
# Expected: 503 { "enabled": false, "reason": "AGENTIC_ENABLED=false", ... }
```

## Turning on Phase 1 readiness check only (still no behavior change)

In `.env`:

```
AGENTIC_ENABLED=true
```

Then `/api/agentic/health` reports `agentic_enabled: true` but every action endpoint still returns `501 Not Implemented` until Phase 2-5 land.

## Phase 2 Deliverables (this commit)

| Module | Purpose |
|---|---|
| `agentic/ingestion/parser.py` | Header-aware Markdown + key-aware JSON parser → `ParsedSection[]` |
| `agentic/ingestion/chunker.py` | Token-aware semantic chunker (paragraph → sentence → hard slice fallback) with overlap |
| `agentic/ingestion/enricher.py` | FinOps metadata: scan_id, source, subscription_ids, resource_types, billing_months, signal_category |
| `agentic/ingestion/embedder.py` | Multi-provider embeddings: Azure OpenAI / OpenAI / fastembed (offline CPU) |
| `agentic/ingestion/qdrant_store.py` | Lazy client, idempotent collection lifecycle, payload-indexed upsert with **auto-recreate on dim mismatch** |
| `agentic/ingestion/pipeline.py` | End-to-end orchestrator with structured result |
| `exporters/scan_report.py` | **Additive hook** — auto-ingests after each scan when `AGENTIC_AUTO_INGEST_AFTER_SCAN=true` (never raises) |
| Endpoints | `POST /api/agentic/ingest` · `GET /api/agentic/ingest/status` |

## Phase 4 Deliverables — Enterprise Hybrid Retrieval Engine

| Module | Purpose |
|---|---|
| `agentic/retrieval/*` | Intent → filters → vector + keyword + SQL + graph → RRF → rerank → compress → citations → prompt |
| `agentic/ingestion/qdrant_store.py` | **Additive** `search_vectors()` read path + v2 payload indexes |
| `agentic/ingestion/embedder.py` | **Additive** `embed_query()` helper |
| Endpoints | `POST /api/agentic/retrieve` · `GET /api/agentic/retrieve/status` · `GET /api/agentic/retrieve/health` |
| Docs | `docs/RETRIEVAL_ENGINE.md` (architecture + Mermaid diagrams) |
| Tests | `tests/test_agentic_phase4.py` |

See `docs/RETRIEVAL_ENGINE.md` for full architecture, sequence diagrams, and verification recipe.

## Phase 5 Deliverables — Planner Agent

| Module | Purpose |
|---|---|
| `agentic/planner/*` | Classify → plan → parallel retrieval → merge → validate → prompt |
| Endpoints | `POST /planner/run`, `/planner/plan`, `GET /planner/domains`, `/planner/status`, `/planner/health`, `/planner/diagnostics`, `POST /chat` |
| Docs | `docs/PLANNER_AGENT.md` |
| Tests | `tests/test_agentic_phase5.py` |

See `docs/PLANNER_AGENT.md` for architecture and sequence diagrams.

## Phase 6 Deliverables — Enterprise MCP Gateway

| Module | Purpose |
|---|---|
| `agentic/mcp/*` | ToolRegistry + MCPGateway + metrics + retrieval tool wrappers |
| `agentic/mcp/adapters/*` | Filesystem, Azure SQL, Azure CLI, GitHub |
| Planner integration | `retrieve_*` handlers invoke `get_gateway()` |
| Endpoints | `GET /mcp/tools`, `POST /mcp/invoke`, `GET /mcp/status`, `GET /mcp/health` |
| Docs | `docs/MCP_GATEWAY.md` |
| Tests | `tests/test_agentic_phase6.py` |

See `docs/MCP_GATEWAY.md` for architecture, rollback strategy, and production checklist.

## Phase 7 Deliverables — Enterprise Recommendation Engine

| Module | Purpose |
|---|---|
| `agentic/recommendations/*` | Enricher, ROI, scoring, executive summary, code examples |
| Integration | Optional `include_recommendations` on planner + retrieval |
| Endpoints | `POST /recommendations/generate`, `GET /recommendations`, `/executive-summary`, `/health` |
| Docs | `docs/RECOMMENDATION_ENGINE.md` |
| Tests | `tests/test_agentic_phase7.py` |

## Phase 8 Deliverables — Continuous Intelligence Engine

| Module | Purpose |
|---|---|
| `agentic/intelligence/*` | Snapshots, delta, trends, lifecycle, executive summaries |
| New SQL tables | `intelligence_scan_snapshots`, `recommendation_lifecycle_events` |
| Endpoints | `/intelligence/compare`, `/trends`, `/lifecycle`, `/executive-summary` |
| Docs | `docs/CONTINUOUS_INTELLIGENCE.md` |
| Tests | `tests/test_agentic_phase8.py` |

See `docs/CONTINUOUS_INTELLIGENCE.md` for architecture and production checklist.
