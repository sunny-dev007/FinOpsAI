# Agentic Platform — Phase Quick Reference

> One-page cheat sheet. For deep dives see `docs/DEVELOPER_ONBOARDING.md` + per-phase docs in this folder.

## At-a-glance

| # | Name | Master flag | Headline module | Endpoint root | Test file |
|---|---|---|---|---|---|
| 1 | Foundation | `AGENTIC_ENABLED` | `agentic/config.py` | `/api/agentic/{health,config}` | `tests/test_agentic_phase1.py` |
| 2 | Ingestion → Qdrant | `QDRANT_ENABLED` | `agentic/ingestion/pipeline.py` | `/api/agentic/ingest[,/status]` | `tests/test_agentic_phase2.py` |
| 3 | Knowledge Layer (SQL) | (uses `AGENTIC_ENABLED`) | `agentic/knowledge/pipeline.py` | `/api/agentic/knowledge/*` | `tests/test_agentic_phase3.py` |
| 4 | Hybrid Retrieval | `RETRIEVAL_ENABLED` | `agentic/retrieval/pipeline.py` | `/api/agentic/retrieve[,/status,/health]` | `tests/test_agentic_phase4.py` |
| 5 | Planner Agent | `PLANNER_ENABLED` | `agentic/planner/pipeline.py` | `/api/agentic/planner/*` | `tests/test_agentic_phase5.py` + `test_chat_routing.py` |
| 6 | MCP Gateway | `MCP_GATEWAY_ENABLED` | `agentic/mcp/gateway.py` | `/api/agentic/mcp/*` | `tests/test_agentic_phase6.py` |
| 7 | Recommendation Engine | `RECOMMENDATIONS_ENABLED` | `agentic/recommendations/pipeline.py` | `/api/agentic/recommendations/*` | `tests/test_agentic_phase7.py` |
| 8 | Continuous Intelligence | `INTELLIGENCE_ENABLED` | `agentic/intelligence/pipeline.py` | `/api/agentic/intelligence/*` | `tests/test_agentic_phase8.py` |

## Dependency chain (each phase depends on those to its left)

```
Phase 1 ─► Phase 2 ─► Phase 3 ─► Phase 4 ─► Phase 5 ─► Phase 7 / 8
              │              │      ▲
              ▼              ▼      │
         scan_exports/   SQL graph  └─ Phase 6 (MCP)
```

- Phase 6 (MCP) is invoked by Phase 5 (Planner) for retrieval-leg execution.
- Phase 7 (Recommendations) optionally attaches to Phase 4/5 results.
- Phase 8 (Intelligence) reads only Phase 3 tables — does not write into earlier layers.

## Routes counted in graph

`agentic/routes.py` declares **41 endpoints** under `/api/agentic/*`. `web/routes/chat.py` exposes **7 chat endpoints** (legacy + agentic + export). All registered via `app.include_router` in `web/app.py`.

## SQL tables (additive only)

| Phase | Table | Created by |
|---|---|---|
| Legacy | `resource_groups`, `resource_inventory`, `resource_metrics`, `resource_costs`, `resource_recommendations`, `scan_report_index` | `db/models.py` |
| 3 | `resource_relationships`, `resource_history`, `enterprise_recommendations` | `agentic/knowledge/models.py` |
| 8 | `intelligence_scan_snapshots`, `recommendation_lifecycle_events` | `agentic/intelligence/store.py` (lazy DDL) |

## Default state matrix (out-of-the-box)

| Flag | Off (default) | On (`deploy/11-configure-agentic-poc.sh`) |
|---|---|---|
| `AGENTIC_ENABLED` | false | true |
| `QDRANT_ENABLED` | false | true |
| `EMBEDDINGS_PROVIDER` | auto | fastembed |
| `MCP_GATEWAY_ENABLED` | false | true |
| `PLANNER_ENABLED` | false | true |
| `RETRIEVAL_ENABLED` | false | true |
| `RETRIEVAL_GENERATE_ANSWER_ENABLED` | false | true |
| `RECOMMENDATIONS_ENABLED` | false | true |
| `INTELLIGENCE_ENABLED` | false | true |
| `AGENTIC_AUTO_INGEST_AFTER_SCAN` | false | true |
| `KNOWLEDGE_AUTO_BUILD_AFTER_INGEST` | false | true |
| `INTELLIGENCE_AUTO_CAPTURE_SNAPSHOT` | false | true |

## Health-check one-liner

```bash
curl -s http://localhost:8080/api/agentic/health | jq '{enabled: .agentic_enabled, subsystems: (.subsystems | with_entries(.value = .value.ready))}'
```

Expected when fully on:

```json
{
  "enabled": true,
  "subsystems": {
    "qdrant": true,
    "embeddings": true,
    "mcp_gateway": true,
    "planner": true,
    "retrieval": true
  }
}
```

## Critical flow IDs (in `code-review-graph`)

Reachable via `query_graph_tool pattern=callers_of target=<name>`:

| Flow | Criticality | Entry |
|---|---|---|
| `cmd_scan` | 0.7923 | `main.py::cmd_scan` |
| `api_scan_start` | 0.7881 | `web/app.py::api_scan_start` |
| `run_after_ingest` | 0.7584 | `agentic/knowledge/pipeline.py::run_after_ingest` |
| `build_plan_only` | 0.7488 | `agentic/planner/pipeline.py::build_plan_only` |
| `run_snapshot_capture` | 0.7441 | `agentic/intelligence/pipeline.py::run_snapshot_capture` |
| `run_trend_analysis` | 0.75 | `agentic/intelligence/pipeline.py::run_trend_analysis` |
| `invoke` | 0.775 | `agentic/mcp/gateway.py::MCPGateway.invoke` |

## Where to find what

| Question | Answer |
|---|---|
| Is this thing turned on? | `GET /api/agentic/health` |
| Did the last ingest succeed? | `GET /api/agentic/ingest/status` |
| Why did chat call this leg? | Look for `_tool_trace_from_planner` SSE event; check `agentic/planner/chat_routing.py::route_chat_query` |
| What tables changed in this scan? | `azscan.resource_history` for snapshots; `intelligence_scan_snapshots` for the rollup |
| LLM keeps 429ing | Set `EMBEDDINGS_PROVIDER=fastembed`, switch `PLANNER_DEFAULT_PROVIDER=anthropic` |
| MCP tool not appearing in `/mcp/tools` | Check `MCP_ENABLED_ADAPTERS` contains the slug AND `MCP_GATEWAY_ENABLED=true` |
| Need to rebuild the code graph | `cd repo && /Users/sunny.kushwaha/code-review-graph/.venv/bin/code-review-graph build --repo . && postprocess && wiki` |
