# Azure Scanner Scripts — Project Context

## What It Is
A production-ready Azure infrastructure scanner (FinOps + visibility tool).
Collects data from Azure APIs → stores in PostgreSQL → exposes via CLI and web dashboard.

## Tech Stack
- **CLI**: `typer` + `rich` (`main.py`)
- **Web**: `FastAPI` + `Jinja2` + SSE (`web/app.py`, `uvicorn`)
- **DB**: PostgreSQL via `SQLAlchemy` async + `asyncpg`
- **Azure SDKs**: `azure-mgmt-resourcegraph`, `azure-mgmt-monitor`, `azure-mgmt-costmanagement`, `azure-mgmt-advisor`, `azure-identity`
- **Config**: `pydantic-settings` from `.env` (`config/settings.py`, `lru_cache` singleton)
- **Retry**: `tenacity` (`utils/retry.py`)
- **Logging**: `structlog` (`utils/logger.py`)

## File Map
```
main.py                  CLI entry point
web/app.py               FastAPI app (auth, scan, insights, search APIs)
exporters/ai_insights.py Category-scoped analysis + chat + format_chat_reply
integrations/azure_search.py Azure AI Search (Free tier)
web/templates/dashboard.html Dashboard + AI Insights tab + floating chatbot
scanners/inventory.py    Resource Graph KQL → resource_groups + resource_inventory
scanners/metrics.py      Azure Monitor → resource_metrics (METRIC_MAP: 14 resource types)
scanners/costs.py        Cost Management → resource_costs (INR+USD dual currency)
scanners/advisor.py      Azure Advisor → resource_recommendations
db/models.py             SQLAlchemy ORM — 5 tables
db/repository.py         All DB writes (upsert helpers + delete_scan_data + get_scan_summary)
db/connection.py         Async engine + session factory + init_db/close_db
config/settings.py       Pydantic settings (AZURE_*, POSTGRES_*, tuning knobs)
utils/auth.py            get_credential() + get_async_credential() — SP→CLI chain, lru_cache
utils/retry.py           @azure_retry_sync / @azure_retry (tenacity, retries 429/500-504)
utils/pagination.py      paginate_next_link / paginate_resource_graph / paginate_cost_management
utils/logger.py          configure_logging / get_logger / bind_scan_context
tests/conftest.py        Injects minimal env vars for Settings in tests
tests/test_*.py          Unit tests per scanner (4 files)
```

## Scanner Pipeline (must run in order — each depends on previous DB output)
1. **inventory** → Resource Graph KQL (ResourceContainers + Resources), batches of 200, back-fills RG resource_count
2. **metrics** → Azure Monitor per resource per METRIC_MAP entry, 3 windows (7d/30d/60d), avg/min/max/p95
3. **costs** → Cost Management grouped by ResourceId/ServiceName/Meter/BillingMonth, skipToken pagination
4. **advisor** → AdvisorManagementClient.recommendations.list(), extracts savings from extended_properties

## Database — 5 Tables (all UPSERT on conflict → idempotent re-scans)
| Table | Conflict Key |
|---|---|
| `resource_groups` | `resource_group_id` |
| `resource_inventory` | `resource_id` |
| `resource_metrics` | `(resource_id, metric_name, window_days, window_start)` |
| `resource_costs` | `(resource_id, billing_month, meter_name)` |
| `resource_recommendations` | `recommendation_id` |

## Key Design Decisions
- **Async throughout**: asyncpg, SQLAlchemy async, `asyncio.Semaphore` for concurrency caps
- **Resource Graph over ARM**: single KQL across all subscriptions — much faster than per-RG ARM calls
- **close_db() inside same event loop**: called inside `_orchestrate()` / `cmd_report()`, NOT in a `finally:` block outside `asyncio.run()` — avoids "Event loop is closed" teardown error
- **Pre-scan purge**: `delete_scan_data_for_subscriptions()` before each scan → authoritative snapshot
- **Logout wipe**: `delete_all_scan_data()` truncates all 5 tables on logout — no data leaks between accounts
- **Credential caching**: `lru_cache` on `get_credential()` / `get_async_credential()` — must be `.cache_clear()`ed on login/logout (done in `_process_login_result()` and `api_logout()`)
- **Cross-tenant Monitor fix**: `_make_monitor_client()` uses `AzureCliCredential(tenant_id=...)` — Monitor enforces issuer = subscription's home tenant
- **Single-user web app**: `scan_state` + `auth_state` are module-level dicts — Redis needed for multi-user

## Auth Flow
- **Credential chain**: `ClientSecretCredential` (SP via env vars) → `AzureCliCredential` fallback
- **Web device-code**: `az login --use-device-code` subprocess, stdout+stderr read concurrently to avoid pipe deadlock
- **Web SP**: sets `AZURE_*` env vars, clears caches, runs `az login --service-principal`

## Web App Routes
| Method | Path | Purpose |
|---|---|---|
| GET | `/` | Login page |
| GET | `/subscriptions` | Pick subscriptions |
| GET | `/scan` | Scan page |
| GET | `/dashboard` | Summary + inventory + costs + recs |
| GET | `/metrics` | Metrics Explorer (accordion RG→resource→metric→windows) |
| POST | `/api/auth/login-cli/start` | Start device-code login |
| GET | `/api/auth/login-cli/poll` | Poll for device code / completion |
| POST | `/api/auth/login-sp` | Service principal login |
| POST | `/api/auth/logout` | Wipes DB + clears state |
| POST | `/api/scan/start` | Start background asyncio.Task scan |
| GET | `/api/scan/stream` | SSE stream (300ms ticks) |
| GET | `/api/data/summary` | Aggregate counts |
| GET | `/api/data/inventory` | Paginated + filtered resources |
| GET | `/api/data/costs` | Top 100 cost rows |
| GET | `/api/data/recommendations` | Advisor recs ordered by impact |
| GET | `/api/data/metrics-tree` | Hierarchical metrics for Metrics Explorer |
| GET | `/api/insights/overview` | AI Insights categories + AI configured flag |
| GET | `/api/insights/{category}/findings` | Category findings + connected sources |
| POST | `/api/insights/{category}/analyze` | Scoped leadership analysis |
| POST | `/api/insights/chat` | Floating chatbot (category + history) |
| GET | `/api/search/query` | Azure AI Search keyword query |
| POST | `/api/search/reindex` | Trigger blob indexer |

## Settings (all from .env)
```
AZURE_TENANT_ID, AZURE_CLIENT_ID, AZURE_CLIENT_SECRET
AZURE_SUBSCRIPTION_ID          # optional — blank = scan all
POSTGRES_HOST/PORT/DB/USER/PASSWORD/POOL_SIZE/MAX_OVERFLOW
METRICS_LOOKBACK_DAYS=30
COST_LOOKBACK_DAYS=30
MAX_CONCURRENT_SUBSCRIPTIONS=5
MAX_CONCURRENT_RESOURCES=50
PAGE_SIZE=1000
MAX_RETRIES=3
```

## Known Issues / TODOs
- `INR_TO_USD = 1/83.5` hardcoded in `scanners/costs.py:41` — update periodically or fetch live
- `action_link` field on Advisor recommendations is always `None` (`scanners/advisor.py:90`) — parsing sets `recommendation_type_id` but never populates the link
- `microsoft.web/staticsites` and `microsoft.insights/actiongroups` in `METRIC_MAP` have empty metric lists — intentional (documents coverage)

## Run Commands
```bash
# CLI
python main.py scan                        # all steps
python main.py scan --only inventory       # single step
python main.py report                      # DB summary
python main.py check                       # verify Azure + PG connectivity

# Web
.venv/bin/python -m uvicorn web.app:app --reload --port 8080

# Tests
pytest tests/
```

<!-- code-review-graph MCP tools -->
## MCP Tools: code-review-graph

**IMPORTANT: This project has a knowledge graph. ALWAYS use the
code-review-graph MCP tools BEFORE using Grep/Glob/Read to explore
the codebase.** The graph is faster, cheaper (fewer tokens), and gives
you structural context (callers, dependents, test coverage) that file
scanning cannot.

### When to use graph tools FIRST

- **Exploring code**: `semantic_search_nodes_tool` or `query_graph_tool` instead of Grep
- **Understanding impact**: `get_impact_radius_tool` instead of manually tracing imports
- **Code review**: `detect_changes_tool` + `get_review_context_tool` instead of reading entire files
- **Finding relationships**: `query_graph_tool` with callers_of/callees_of/imports_of/tests_for
- **Architecture questions**: `get_architecture_overview_tool` + `list_communities_tool`

Fall back to Grep/Glob/Read **only** when the graph doesn't cover what you need.

### Key Tools

| Tool | Use when |
| ------ | ---------- |
| `detect_changes_tool` | Reviewing code changes — gives risk-scored analysis |
| `get_review_context_tool` | Need source snippets for review — token-efficient |
| `get_impact_radius_tool` | Understanding blast radius of a change |
| `get_affected_flows_tool` | Finding which execution paths are impacted |
| `query_graph_tool` | Tracing callers, callees, imports, tests, dependencies |
| `semantic_search_nodes_tool` | Finding functions/classes by name or keyword |
| `get_architecture_overview_tool` | Understanding high-level codebase structure |
| `refactor_tool` | Planning renames, finding dead code |

### Workflow

1. The graph auto-updates on file changes (via hooks).
2. Use `detect_changes_tool` for code review.
3. Use `get_affected_flows_tool` to understand impact.
4. Use `query_graph_tool` pattern="tests_for" to check coverage.
