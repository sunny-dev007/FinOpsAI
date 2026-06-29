# Enterprise MCP Gateway

> **Phase 6** — generic tool invoke layer for the Enterprise AI Cloud Intelligence Platform.
> **Default state:** `MCP_GATEWAY_ENABLED=false`. Retrieval tools (`retrieval.*`) remain routable for the Planner even when the flag is off.

---

## Overview

The MCP Gateway provides a single invoke surface for:

| Consumer | Usage |
|---|---|
| **Planner Agent** | All retrieval legs (`retrieval.vector`, `retrieval.keyword`, `retrieval.sql`, `retrieval.graph`) |
| **HTTP API** | `POST /api/agentic/mcp/invoke` |
| **Future agents** | Register tools without changing Planner logic |

External adapters (Filesystem, Azure SQL, Azure CLI, GitHub) are feature-flagged and allowlisted.

---

## Architecture

```mermaid
flowchart TB
    subgraph Consumers
        P[Planner Agent]
        API[FastAPI /mcp/invoke]
        FUT[Future Agents]
    end

    subgraph Gateway
        GW[MCPGateway]
        REG[ToolRegistry]
        MET[Metrics]
    end

    subgraph Internal
        RV[retrieval.vector]
        RK[retrieval.keyword]
        RS[retrieval.sql]
        RG[retrieval.graph]
    end

    subgraph Adapters
        FS[Filesystem]
        SQL[Azure SQL]
        CLI[Azure CLI]
        GH[GitHub]
    end

    P --> GW
    API --> GW
    FUT --> GW
    GW --> REG
    GW --> MET
    REG --> RV
    REG --> RK
    REG --> RS
    REG --> RG
    REG --> FS
    REG --> SQL
    REG --> CLI
    REG --> GH
```

---

## Invoke Flow

```mermaid
sequenceDiagram
    participant Planner
    participant Gateway as MCPGateway
    participant Registry as ToolRegistry
    participant Leg as retrieval.vector

    Planner->>Gateway: invoke("retrieval.vector", args)
    Gateway->>Gateway: retry + timeout
    Gateway->>Registry: invoke(tool, args)
    Registry->>Leg: vector_search(...)
    Leg-->>Registry: RetrievalHit[]
    Registry-->>Gateway: serialised hits
    Gateway-->>Planner: ToolInvokeResult
```

---

## Package Map

```
agentic/mcp/
├── __init__.py           Public exports
├── models.py             ToolDefinition, ToolInvokeRequest, ToolInvokeResult
├── registry.py           ToolRegistry — adapter + retrieval registration
├── gateway.py            MCPGateway — retries, timeout, metrics
├── metrics.py            Cumulative invoke counters
├── retrieval_tools.py    Wraps hybrid retrieval legs (no retrieval module changes)
└── adapters/
    ├── base.py           BaseAdapter ABC
    ├── filesystem.py     Sandboxed read under MCP_FILESYSTEM_ROOT
    ├── azure_sql.py      Read-only SELECT + table counts
    ├── azure_cli.py      Allowlisted `az` subprocess
    └── github.py         Code search + file fetch (PyGithub)
```

---

## Tool Registry

The registry is the extension point for new MCP tools:

```python
from agentic.mcp.registry import get_registry

reg = get_registry()
reg.register_custom("terraform.plan", my_async_handler)
```

Adapters implement `BaseAdapter` and call `register_adapter()` at startup. The Planner never imports adapter modules directly.

---

## Feature Flags

| Variable | Default | Purpose |
|---|---|---|
| `MCP_GATEWAY_ENABLED` | `false` | Enables external adapter invoke + discovery |
| `MCP_ENABLED_ADAPTERS` | `filesystem,azure_sql,github,azure_cli` | Allowlist subset |
| `MCP_FILESYSTEM_ROOT` | `scan_exports` | Sandbox root (relative to project) |
| `MCP_AZURE_CLI_ALLOWLIST` | `account,group,...` | Top-level `az` commands |
| `MCP_INVOKE_TIMEOUT_SECONDS` | `60` | Per-invoke timeout |
| `MCP_MAX_RETRIES` | `2` | Transient failure retries |
| `GITHUB_TOKEN` | — | GitHub PAT |
| `GITHUB_DEFAULT_REPO` | — | Default `owner/repo` |

**Important:** `retrieval.*` tools work when `MCP_GATEWAY_ENABLED=false`. Only external adapters require the flag.

---

## HTTP Endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/agentic/mcp/tools` | List registered tools |
| `POST` | `/api/agentic/mcp/invoke` | Execute a tool |
| `GET` | `/api/agentic/mcp/status` | Adapter registration + flag state |
| `GET` | `/api/agentic/mcp/health` | Health probe + cumulative metrics |

### Example invoke

```bash
curl -X POST http://localhost:8080/api/agentic/mcp/invoke \
  -H "Content-Type: application/json" \
  -d '{"tool":"retrieval.vector","arguments":{"query":"idle VMs"}}'
```

---

## Planner Integration

The Planner's `retrieve_*` handlers call `get_gateway().invoke(f"retrieval.{leg}", args)` instead of importing retrieval modules directly. The retrieval pipeline (`agentic/retrieval/`) is unchanged.

When adding enrichment tasks (e.g. `filesystem.read` for scan exports), register the tool and add a plan task — no changes to gateway invoke logic.

---

## Adding Future Adapters (Terraform, Docker, Kubernetes, Mermaid)

1. Create `agentic/mcp/adapters/<name>.py` extending `BaseAdapter`.
2. Register in `_build_default_registry()` in `registry.py`.
3. Add adapter name to `MCP_ENABLED_ADAPTERS` in `.env`.
4. Optionally use `register_custom()` for lightweight handlers without a full adapter class.

The Planner and Gateway invoke path stay the same.

---

## Rollback Strategy

1. Set `MCP_GATEWAY_ENABLED=false` — disables external adapters immediately; retrieval legs continue via gateway.
2. To bypass gateway entirely (emergency): revert `agentic/planner/pipeline.py` retrieve handler to direct retrieval imports (single function).
3. Remove `include_router(agentic.routes)` from `web/app.py` if rolling back the entire agentic layer.
4. No database migrations — MCP Gateway is stateless.

---

## Production Readiness Checklist

- [ ] `AGENTIC_ENABLED=true` in target environment
- [ ] `MCP_GATEWAY_ENABLED=true` only when external tools are required
- [ ] `MCP_ENABLED_ADAPTERS` trimmed to minimum needed adapters
- [ ] `MCP_FILESYSTEM_ROOT` points to a dedicated sandbox (not project root)
- [ ] `GITHUB_TOKEN` scoped read-only; stored in secret manager
- [ ] `MCP_AZURE_CLI_ALLOWLIST` reviewed — no write commands
- [ ] Monitor `/api/agentic/mcp/health` (`cumulative_metrics.invocations_failed`)
- [ ] Alert on sustained 502 from `/api/agentic/mcp/invoke`
- [ ] Run `pytest tests/test_agentic_phase6.py` in CI
- [ ] Verify Planner with `MCP_GATEWAY_ENABLED=false` (retrieval-only path)

---

## Related Docs

- [Hybrid Retrieval Engine](./RETRIEVAL_ENGINE.md)
- [Planner Agent](./PLANNER_AGENT.md)
- [Agentic README](../agentic/README.md)
