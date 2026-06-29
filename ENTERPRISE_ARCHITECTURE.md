# Azure FinOps Scanner — Enterprise Architecture & Reverse-Engineering Documentation

> **Audience:** CTO · CIO · Solution Architect · Principal Engineer · Backend Developers · DevOps · QA · Product Manager · Enterprise Clients
> **Document Class:** Enterprise reference. Production-grade. Not summarized.
> **Source-of-truth Date:** Generated against full codebase scan (82 files · 3,005 graph nodes · 19,263 edges · 13 communities · 375 execution flows).
> **Tone:** Microsoft / Google / OpenAI engineering whitepaper.

---

## TABLE OF CONTENTS

| Part | Title |
|---|---|
| 1 | Project Overview |
| 2 | Complete Business Flow |
| 3 | System Architecture (HLD) |
| 4 | Low-Level Design (LLD) |
| 5 | Complete Code Flow |
| 6 | AI Architecture |
| 7 | Database Documentation |
| 8 | Security Documentation |
| 9 | DevOps Documentation |
| 10 | Performance |
| 11 | Business Value |
| 12 | Client Presentation |
| 13 | Knowledge Transfer (KT) |
| 14 | Reverse-Engineering Report — Every Dependency |
| 15 | Code Quality Review |
| **16** | **Enterprise Agentic AI Layer (Phases 1–8)** |
| **17** | **Updated Route Index + Graph + Data Stores** |

---

# PART 1 — PROJECT OVERVIEW

## 1.1 Purpose

The **Azure FinOps Scanner** is a multi-tenant cloud cost-optimization and infrastructure-visibility platform that ingests live Azure telemetry, normalises it into an analytic SQL store, and exposes both a **rule-based optimisation engine** and a **multi-provider AI reasoning layer** (Anthropic Claude, Azure OpenAI, OpenAI). It is the operational hub for a FinOps team to answer five questions about an Azure estate within minutes:

1. **What do we own?** (Inventory)
2. **How is it performing?** (Utilization)
3. **What is it costing us?** (Billing)
4. **What is wasteful, idle, or risky?** (Signals + Advisor)
5. **What should we do this week, month, and quarter?** (AI roadmap)

## 1.2 Business Problem

| Problem in Industry | Cost of the Problem | How This App Solves It |
|---|---|---|
| Azure estates grow organically; nobody owns the "what do we have" question | 15–35 % cloud waste industry average (Flexera State-of-Cloud) | Single-pane Resource Graph scan across all subscriptions |
| FinOps teams piece together CSV exports from 4 Azure consoles | 4–8 person-hours per cost review | One SSE-streamed scan + dashboards in <90 seconds |
| AI tools hallucinate Azure resource names that don't exist | Wrong recommendations destroy stakeholder trust | Evidence-bounded prompts: AI sees only scan JSON, refuses outside knowledge |
| Different stakeholders need different lenses (cost / security / utilization) | Shared dashboards = noise | Three category-scoped AI Insights surfaces (cost · compliance/security · utilization) |
| Recommendations live in Azure Advisor; no executive-ready narrative | Boards don't read raw Advisor rows | AI Analyst returns `executive_summary`, `health_score`, `roadmap`, INR savings estimate |
| Multi-tenant browsers share state on shared dashboards | Cross-account data leakage risk | Per-browser cookie-scoped session isolation + DB truncate on logout |

## 1.3 Why This Application Exists

The application exists to convert raw Azure telemetry into **board-ready FinOps decisions** without manual data wrangling. It is the **automation layer between Azure APIs and the C-suite slide**. The differentiation: it is **AI-grounded but evidence-bounded** — the LLM never improvises resource names; it cites only what the scan saw.

## 1.4 Industry Use Cases

| Vertical | Use Case |
|---|---|
| **System Integrators (TCS / Infosys / Nitor)** | Run scans against client subscriptions during cost-optimisation engagements; download Markdown report; brand and deliver |
| **ISVs running multi-tenant SaaS on Azure** | Periodic spend-by-customer attribution + idle-resource cleanup |
| **Internal Platform Engineering** | Pre-migration audit (lift-and-shift to a new region/subscription) |
| **MSPs (Managed Service Providers)** | Embedded FinOps panel in their multi-customer portal |
| **AI Foundry / GenAI teams** | Track Azure OpenAI / Cognitive Services token consumption alongside infra cost |

## 1.5 Target Customers

| Persona | Pain | Buying Trigger |
|---|---|---|
| **CTO of mid-market firm** | "Where is our Azure money going?" | End-of-quarter cost overrun |
| **Cloud FinOps Lead** | Manual CSV gymnastics every Monday | Hiring approval for a FinOps platform |
| **Solution Architect at SI** | Needs deliverables for client cost-optimisation SOW | New customer engagement |
| **Enterprise Architect** | Needs a defensible "right-sizing" plan | Annual budgeting cycle |
| **Startup Founder** | Trial-credit burn rate fear | Pre-Series-A board ask |

## 1.6 Pain Points Solved

1. **Inventory blindness** — Resource Graph KQL pulls every resource in a single round trip; no per-RG iteration.
2. **Spend opacity** — Cost Management API parsed into per-resource, per-meter, per-month rows in INR + USD.
3. **Utilization black box** — Azure Monitor metrics over 7d / 30d / 60d windows with avg / min / max / p95 / total.
4. **Hallucinating AI** — System prompt mandates *"answer using ONLY the JSON evidence provided"* — refusal patterns for empty data.
5. **Single-tenant tooling** — Every browser gets an HttpOnly cookie session; auth/scan/credentials never bleed across tabs.
6. **Restart-fragility** — `web/session_persistence.py` rehydrates browser sessions from `/home/site/data` after Azure App Service restarts.
7. **Cross-tenant Monitor errors** — `AzureCliCredential(tenant_id=...)` per subscription, fixing the classic "InvalidAuthenticationTokenTenant" guest-user issue.
8. **POC budget collapse** — Migrated from PostgreSQL Flexible Server (~$30/mo) to Azure SQL Basic (~$5/mo); saves 80 % of POC infra cost.

## 1.7 Business Value & ROI

| Metric | Baseline (manual) | With This App | Delta |
|---|---|---|---|
| Time to first cost report | 4–8 hrs/analyst | <2 min | **~100×** |
| Idle resource detection cycle | Quarterly | Continuous (on demand) | **~90× faster** |
| Cost of analytical infra | $200+/mo (BI tool license) | $14–18/mo (B1 + Basic SQL) | **~10× cheaper** |
| AI-driven savings identification | Subjective | Quantified per resource in INR | Measurable |
| Multi-engagement reuse (SI use case) | Custom every time | Forked per client | **~5× faster delivery** |

## 1.8 AI Capabilities

| Capability | Implementation |
|---|---|
| **Deep Analysis** | `exporters/ai_analyst.py` → GPT-4o-mini JSON schema (executive summary + health score + recs + roadmap) |
| **Category-Scoped Insights** | `exporters/ai_insights.py` → cost / compliance / utilization, evidence-bounded |
| **Streaming Chat** | `web/routes/chat.py` → SSE multi-provider (Anthropic / Azure OpenAI / OpenAI) |
| **Rich Charts in Chat** | Fenced ```chart```/```kpi``` blocks parsed in React → Recharts |
| **Search-Grounded Q&A** | Azure AI Search Free tier indexes blob-stored Markdown reports |
| **Caching** | Category analysis cached on disk to avoid re-spend |
| **Refusal/Confidence** | LLM returns `confidence: high|medium|low` and `evidence_gaps: [...]` |
| **PDF / PPTX Export** | `exporters/chat_response_export.py` via reportlab + python-pptx |

## 1.9 Expected Users (Daily Active)

| User Type | Sessions/Day | Average Session |
|---|---|---|
| FinOps analyst | 3–5 | 20 min |
| Solution Architect (delivery) | 1–2 | 45 min |
| Executive (dashboard glance) | 1 | 5 min |
| CI/CD scheduled scan | n/a (headless) | <90 s |

## 1.10 Competitor Comparison

| Feature | This App | Azure Cost Management | CloudHealth / Cloudability | Spot.io / Flexera |
|---|---|---|---|---|
| Single-binary CLI + Web | ✅ | ❌ | ❌ | ❌ |
| Multi-tenant browser isolation | ✅ | n/a | ✅ | ✅ |
| Local-first (Docker SQL Edge) | ✅ | ❌ | ❌ | ❌ |
| AI-grounded recommendations | ✅ | Limited | ✅ (paid tier) | ✅ (paid tier) |
| Per-engagement clone (SI use) | ✅ Fork-friendly | ❌ | ❌ | ❌ |
| Monthly cost (POC scale) | ~$15 | $0 (built-in) but limited | $$$$ | $$$$ |
| Inline chart-emission in chat | ✅ | ❌ | ❌ | ❌ |

---

# PART 2 — COMPLETE BUSINESS FLOW

## 2.1 End-to-End Customer Journey

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant Browser
    participant FastAPI as FastAPI (web/app.py)
    participant Session as Browser Session<br/>(cookie + ContextVar)
    participant Azure as Azure AD / ARM
    participant Scanner as Scanner Pipeline
    participant SQL as Azure SQL (azscan)
    participant AI as AI Provider<br/>(Azure OpenAI / Anthropic)
    participant Blob as Blob Storage
    participant Search as Azure AI Search

    User->>Browser: Open https://&lt;app&gt;.azurewebsites.net
    Browser->>FastAPI: GET /
    FastAPI->>Session: ensure_session(request, response)
    Session-->>Browser: Set-Cookie finops_sid
    FastAPI-->>Browser: login.html

    User->>Browser: Click "Login (Device Code)"
    Browser->>FastAPI: POST /api/auth/login-cli/start
    FastAPI->>Azure: DeviceCodeCredential.get_token()
    Azure-->>FastAPI: device_code + URL
    FastAPI-->>Browser: { device_url, device_code }
    User->>Azure: Browser auth + paste code
    Browser->>FastAPI: GET /api/auth/login-cli/poll (loop)
    FastAPI->>Azure: ARM /subscriptions
    Azure-->>FastAPI: subscriptions[]
    FastAPI->>Session: store auth_state + credential

    User->>Browser: Pick subscriptions, click "Start Scan"
    Browser->>FastAPI: POST /api/scan/start
    FastAPI->>Scanner: asyncio.create_task(run_scan_background)
    FastAPI-->>Browser: 200 (immediate)
    Browser->>FastAPI: GET /api/scan/stream (SSE)

    Scanner->>SQL: DELETE old rows (idempotency)
    Scanner->>Azure: Resource Graph KQL
    Azure-->>Scanner: resources[]
    Scanner->>SQL: MERGE inventory + RGs
    Scanner->>Azure: Monitor API (7/30/60d)
    Scanner->>SQL: MERGE metrics
    Scanner->>Azure: Cost Management API
    Scanner->>SQL: MERGE costs
    Scanner->>Azure: Advisor API
    Scanner->>SQL: MERGE recommendations
    Scanner->>Blob: Upload azure_context.md + JSON
    Scanner->>Search: Trigger blob indexer
    Scanner-->>FastAPI: scan_state.status=complete
    FastAPI-->>Browser: SSE final tick

    User->>Browser: Navigate to /dashboard
    Browser->>FastAPI: GET /api/data/summary + /api/data/inventory ...
    FastAPI->>SQL: SELECT scoped to selected_subs
    SQL-->>FastAPI: rows
    FastAPI-->>Browser: JSON

    User->>Browser: Click "Generate AI Analysis"
    Browser->>FastAPI: POST /api/ai/generate
    FastAPI->>SQL: Export → scan_exports/*.md + *.json
    FastAPI->>AI: ChatCompletion (system + scan MD)
    AI-->>FastAPI: { health_score, recs[], roadmap, savings }
    FastAPI->>FastAPI: Save azure_ai_analysis_latest.json
    FastAPI-->>Browser: AI result

    User->>Browser: Open floating chatbot, ask question
    Browser->>FastAPI: POST /api/chat/stream
    FastAPI->>Session: get_browser_session(request)
    FastAPI->>SQL: build scan context for selected_subs
    FastAPI->>AI: streaming chat
    AI-->>Browser: SSE tokens (prose + chart fences)
    Browser->>Browser: Recharts renders inline

    User->>Browser: Export chat to PDF/PPTX
    Browser->>FastAPI: POST /api/finops-chat/export
    FastAPI->>FastAPI: reportlab / python-pptx
    FastAPI-->>Browser: download URL
```

## 2.2 Phase-by-Phase Narrative

### Phase A — Discovery & Trust
- User lands on `/`, FastAPI's `session_middleware` issues HttpOnly cookie `finops_sid`
- Cookie binds a per-browser `BrowserSession` dataclass in memory + persisted JSON snapshot
- No cross-tab, no cross-incognito state leakage

### Phase B — Authentication
- **Device-code path** uses `azure.identity.DeviceCodeCredential` directly (no `az` CLI subprocess on Linux App Service — solves the original pipe-deadlock issue)
- Subscriptions listed via **ARM REST** (`/subscriptions?api-version=2022-12-01`) to include Warned/PastDue accounts the SDK model hides
- Credentials stored in `web/azure_credentials.py` keyed by session — MSAL `TokenCachePersistenceOptions` persists tokens to `/home/.IdentityService` on App Service

### Phase C — Scope Selection
- User picks subscriptions; selection saved in `auth_state.selected_subs`
- Every dashboard/data API filters by these IDs — server-side enforced, not just UI

### Phase D — Scan Execution
- `POST /api/scan/start` spawns `asyncio.Task`, registered in `_active_tasks` set (prevents GC of unawaited background task)
- `_push_log()` writes to ring buffer; SSE stream replays new lines every 300 ms
- Pre-scan: `delete_scan_data_for_subscriptions(selected)` — authoritative snapshot
- Order strict: inventory → metrics → costs → advisor → ai_export
- Each scanner wraps Azure SDK calls in `@azure_retry_sync` (429/500-504 backoff)

### Phase E — Persistence
- All writes through SQL Server **MERGE** statements (idempotent re-scan)
- Tables in `azscan` schema on shared `FEAppDB` — `dbo` untouched
- Connection pool size 10 + 20 overflow via aioodbc

### Phase F — Reporting
- AI Export auto-generates 3 files in `scan_exports/`:
  - `azure_context_latest.md` (LLM-ready Markdown)
  - `azure_data_latest.json` (full JSON payload)
  - `azure_signals_latest.json` (rule-based signals only)
- Optionally uploaded to Blob Storage container `azurescannerreport`
- Optionally indexed by Azure AI Search (Free F0 tier, 50 MB / 3 indexes)

### Phase G — Analysis & Decision
- Dashboard shows live KPIs (resources, RGs, metric rows, billing rows, AI signals)
- AI Insights tab → 3 category cards (Cost / Compliance / Utilization)
- Each category renders rule-based findings + on-demand AI deep-dive
- Floating chatbot → streamed multi-provider chat with Recharts visualisations

### Phase H — Distribution
- Export chat to PDF (reportlab) or PPTX (python-pptx)
- Download `azure_context_latest.md` and paste into any external LLM
- Blob archive serves as audit trail per scan

---

# PART 3 — SYSTEM ARCHITECTURE (HLD)

## 3.1 Logical Architecture

```mermaid
graph TB
    subgraph Client
        Browser[Browser<br/>Jinja templates + React island]
        CLI[CLI: typer + rich]
    end

    subgraph "Web Tier — App Service Linux B1 (Python 3.12)"
        Uvicorn[uvicorn / FastAPI]
        Mid[Session Middleware<br/>browser_session.py]
        Routes[web/app.py<br/>38 routes]
        ChatRouter[web/routes/chat.py<br/>FinOps chat APIs]
    end

    subgraph "Application Services"
        Scanners[scanners/<br/>inventory · metrics · costs · advisor]
        Exporters[exporters/<br/>scan_report · ai_analyst · ai_insights · blob · chat_export]
        Integrations[integrations/<br/>azure_search]
        Auth[utils/auth.py<br/>SP→CLI chain · device-code · session creds]
        SubsUtil[utils/subscriptions.py<br/>ARM REST listing]
    end

    subgraph "Data Tier"
        SQL[(Azure SQL Database<br/>FEAppDB / schema=azscan<br/>5 operational tables + scan_report_index)]
        Blob[(Azure Blob Storage<br/>azurescannerreport)]
        SessionFiles[/home/site/data/<br/>finops-sessions/*.json/]
        ExportFiles[scan_exports/<br/>*.md / *.json]
    end

    subgraph "AI & Search"
        AzOpenAI[Azure OpenAI<br/>gpt-4o-mini]
        OpenAI[OpenAI API]
        Anthropic[Anthropic Claude]
        AISearch[Azure AI Search<br/>Free F0 tier]
    end

    subgraph "External Azure Control Plane"
        ARM[Azure ARM]
        RG[Resource Graph]
        Monitor[Azure Monitor]
        CostMgmt[Cost Management]
        Advisor[Azure Advisor]
        AAD[Azure AD]
    end

    Browser -->|HTTPS + Cookie| Uvicorn
    CLI --> Scanners
    Uvicorn --> Mid --> Routes
    Routes --> ChatRouter
    Routes --> Scanners
    Routes --> Exporters
    Routes --> Auth
    Routes --> SubsUtil

    Scanners --> RG
    Scanners --> Monitor
    Scanners --> CostMgmt
    Scanners --> Advisor
    SubsUtil --> ARM
    Auth --> AAD

    Scanners --> SQL
    Routes --> SQL
    Exporters --> SQL
    Exporters --> Blob
    Exporters --> ExportFiles
    Integrations --> AISearch
    Mid --> SessionFiles

    Exporters --> AzOpenAI
    Exporters --> OpenAI
    ChatRouter --> Anthropic
    ChatRouter --> AzOpenAI
    ChatRouter --> OpenAI
    Routes --> AISearch
```

## 3.2 Component Inventory & Rationale

| Component | Why it exists | Why this choice |
|---|---|---|
| **FastAPI** | High-performance async web framework | Type-safe; native async; auto OpenAPI; SSE-friendly |
| **Jinja2** | Server-rendered HTML for primary UI | Zero build step for ops dashboards |
| **React (Vite)** | Rich chat panel with charts | Recharts ecosystem; minimal bundle; mounts into Jinja shell |
| **Recharts** | Inline chart rendering | SVG-based; tree-shakable; works inline with markdown stream |
| **SQLAlchemy 2 async + aioodbc** | DB layer with MERGE upserts | SQL Server requires ODBC; aioodbc gives true async |
| **Azure SQL Database (Basic 5 DTU)** | Persistent analytic store | Cheapest managed SQL; matches existing client infra |
| **Azure SQL Edge (Docker)** | Local dev DB | Lightweight SQL Server; identical T-SQL syntax |
| **azure-identity (DeviceCodeCredential)** | Web auth replacing `az` subprocess | No CLI dependency on Linux App Service |
| **azure-mgmt-resourcegraph** | Single KQL → all resources | Eliminates per-RG ARM iteration |
| **azure-mgmt-monitor** | Time-series metrics | Official SDK; granular aggregation control |
| **azure-mgmt-costmanagement** | Real billing | Authoritative cost source (not estimates) |
| **azure-mgmt-advisor** | Best-practice recs | Free Microsoft data |
| **structlog** | Structured JSON logs | Machine-parseable on App Service; key/value pairs |
| **tenacity** | Retry decorator | Exponential backoff, predicate-based retry |
| **pydantic-settings** | `.env` → typed config | Validates types; lru-cached singleton |
| **typer + rich** | CLI with colour | Same business code, different IO surface |
| **httpx** | Async HTTP for ARM REST + AI Search | Native async; HTTP/2 ready |
| **openai 1.97 / anthropic 0.49** | LLM SDKs | Multi-provider for resilience + customer choice |
| **azure-storage-blob** | Report archive | Audit + AI Search source |
| **python-pptx + reportlab** | Export chat to deck/PDF | Stakeholder-ready artifacts |
| **structured logger + ctxvar** | Per-request context | `bind_scan_context()` injects `scanner` into every log line |

## 3.3 Deployment Topology (Production)

```mermaid
graph LR
    Dev[Developer Machine] -->|az + deploy/| Cloud
    subgraph Cloud[Azure South India]
        ASP[App Service Plan B1 Linux]
        WA[Web App azfinops-scanner-app]
        SS[Azure SQL Server azfinops-sql-south01]
        DB[(FEAppDB / schema=azscan)]
        SA[Storage Account docstorage7]
        BLOB[(Container: azurescannerreport)]
        SEARCH[Azure AI Search Free F0]
        AOAI[Azure OpenAI Foundry gpt-4o-mini]
        KV[App Settings encrypted]
    end

    ASP --> WA
    WA -->|aioodbc/ODBC18| DB
    SS --> DB
    WA -->|MSI or conn-string| BLOB
    WA -->|api-key| SEARCH
    WA -->|api-key| AOAI
    SA --> BLOB
    SEARCH -.indexer.-> BLOB
    WA -.env vars.-> KV
```

## 3.4 Scalability Boundaries (Current)

| Axis | Limit | Mitigation Path |
|---|---|---|
| Concurrent web users | ~5 (in-memory state) | Redis-backed session + auth state |
| Subscriptions per scan | ~50 (semaphore 5) | Increase `MAX_CONCURRENT_SUBSCRIPTIONS` + B2 SKU |
| Resources per scan | ~10k (semaphore 50) | Batch sizing + B2/B3 SKU |
| AI Search documents | 50 MB Free F0 | Upgrade to Basic |
| DB size | 2 GB Basic | Upgrade to S1 (250 GB) |

---

# PART 4 — LOW-LEVEL DESIGN (LLD)

## 4.1 Folder Structure

```
Azure-Scanner-Scripts/
├── main.py                        CLI entrypoint (typer)
├── requirements.txt               Pinned dependencies
├── docker-compose.yml             Azure SQL Edge for local dev
├── start_web.sh                   Convenience launcher
├── .env / .env.example            Pydantic settings source
│
├── config/
│   ├── __init__.py
│   └── settings.py                Pydantic Settings; SQL+Blob+AI+Search config
│
├── db/
│   ├── __init__.py
│   ├── connection.py              Async engine + session factory
│   ├── models.py                  SQLAlchemy ORM (5 tables + scan_report_index)
│   ├── repository.py              MERGE upserts + DELETE/TRUNCATE
│   ├── schema.py                  azscan schema qualifier
│   └── sql_helpers.py             T-SQL fragments (PAGINATE, expanding IN)
│
├── scanners/
│   ├── __init__.py
│   ├── inventory.py               Resource Graph KQL
│   ├── metrics.py                 Azure Monitor (METRIC_MAP 14 types)
│   ├── costs.py                   Cost Management
│   └── advisor.py                 Azure Advisor
│
├── exporters/
│   ├── __init__.py
│   ├── scan_report.py             Markdown + JSON export + signals
│   ├── ai_analyst.py              Single-shot GPT-4o-mini deep analysis
│   ├── ai_insights.py             Category-scoped grounded analysis + chat
│   ├── chat_response_export.py    PDF / PPTX exporter
│   └── blob_storage.py            Azure Blob upload + Managed Identity
│
├── integrations/
│   ├── __init__.py
│   └── azure_search.py            Azure AI Search REST (search/run indexer)
│
├── utils/
│   ├── __init__.py
│   ├── auth.py                    Credential chain + session creds
│   ├── subscriptions.py           ARM REST subscription lister
│   ├── retry.py                   @azure_retry / @azure_retry_sync (tenacity)
│   ├── pagination.py              Resource Graph + Cost Mgmt + nextLink helpers
│   └── logger.py                  structlog configure + bind_scan_context
│
├── web/
│   ├── __init__.py
│   ├── app.py                     38 FastAPI routes
│   ├── azure_credentials.py       Per-session credential storage
│   ├── browser_session.py         Cookie + ContextVar session
│   ├── session_persistence.py     Disk persistence of session JSON
│   ├── routes/
│   │   ├── __init__.py
│   │   └── chat.py                FinOps chat router (Anthropic/OpenAI/Azure OpenAI)
│   └── templates/
│       ├── base.html              Layout + nav + Tailwind via CDN
│       ├── login.html             Device-code + SP login
│       ├── subscriptions.html     Picker
│       ├── scan.html              SSE live progress
│       ├── dashboard.html         KPIs + tabs + AI panel
│       └── metrics.html           Hierarchical metrics explorer
│
├── frontend/                      React (Vite) island
│   ├── package.json
│   ├── vite.config.js
│   └── src/
│       ├── main.jsx               Mount point
│       └── components/finops-chat/
│           ├── FinOpsChatPanel.jsx
│           ├── parseSegments.js   Chart/KPI fence parser
│           ├── chartUtils.js
│           ├── formatMarkdown.js
│           ├── chatStorage.js     LocalStorage persistence
│           ├── chatExport.js
│           └── FinOpsChatPanel.css
│
├── scripts/
│   ├── ensure_local_db.py         Bootstrap local SQL schema
│   ├── copy_sql_scan_data.py      Cross-env data copy
│   └── migrate_dbo_to_azscan.py   Schema migration helper
│
├── deploy/
│   ├── 01-provision-infra.sh
│   ├── 02-deploy-app.sh
│   ├── 03-sync-db-password.sh
│   ├── 04-remove-postgres.sh
│   ├── 05-migrate-to-existing-sql.sh
│   ├── 06-remove-legacy-sql.sh
│   ├── 07-configure-blob-storage.sh
│   ├── 08-provision-ai-search.sh
│   ├── 09-configure-azure-openai.sh
│   ├── 10-configure-anthropic.sh
│   ├── startup.sh                 App Service startup
│   ├── common.sh
│   └── deploy.sh                  Master orchestrator
│
├── tests/                         pytest + asyncio
│   ├── conftest.py
│   ├── test_inventory.py
│   ├── test_metrics.py
│   ├── test_costs.py
│   ├── test_advisor.py
│   ├── test_ai_insights.py
│   ├── test_auth_tenant.py
│   ├── test_azure_search.py
│   ├── test_blob_storage.py
│   ├── test_browser_session.py
│   ├── test_chat_response_export.py
│   ├── test_finops_chat_providers.py
│   ├── test_finops_chat_stream.py
│   ├── test_session_persistence.py
│   ├── test_subscriptions.py
│   └── test_web_login.py
│
└── scan_exports/                  Generated output
    ├── azure_context_latest.md
    ├── azure_data_latest.json
    ├── azure_signals_latest.json
    └── azure_ai_analysis_latest.json
```

## 4.2 Layered Responsibilities

| Layer | Responsibility | Modules |
|---|---|---|
| **Presentation** | Render HTML, serve static, mount React | `web/templates/`, `frontend/` |
| **Controller** | HTTP routing, request validation | `web/app.py`, `web/routes/chat.py` |
| **Session** | Per-browser isolation, persistence | `web/browser_session.py`, `web/session_persistence.py` |
| **Domain Service** | Scanner orchestration, AI orchestration | `scanners/`, `exporters/` |
| **Integration** | Azure SDK + REST adapters | `utils/auth.py`, `utils/subscriptions.py`, `integrations/azure_search.py` |
| **Repository** | DB CRUD + MERGE upserts | `db/repository.py`, `db/sql_helpers.py` |
| **Entity** | ORM mapping | `db/models.py` |
| **Cross-cutting** | Retry, logging, pagination, config | `utils/retry.py`, `utils/logger.py`, `utils/pagination.py`, `config/settings.py` |

## 4.3 Key Patterns

| Pattern | Usage |
|---|---|
| **Singleton (via `lru_cache`)** | `get_settings()`, `get_credential()`, `get_async_credential()` |
| **Strategy** | AI provider selection (`anthropic` / `azure_openai` / `openai`) |
| **Decorator** | `@azure_retry_sync`, `@azure_retry` from `tenacity` |
| **Repository** | `db/repository.py` — pure CRUD; SQL kept out of scanners |
| **Async Producer/Consumer** | `asyncio.Semaphore(N)` caps concurrent Monitor calls |
| **Server-Sent Events** | `/api/scan/stream`, `/api/chat/stream` — long-lived `StreamingResponse` |
| **Context-Var Scoping** | `_current_session_id: ContextVar` per-request session binding |
| **Idempotent Upsert** | T-SQL `MERGE` keyed on natural unique constraints |
| **Authoritative Snapshot** | `delete_scan_data_for_subscriptions()` before each scan |
| **Token Cache Persistence** | MSAL `TokenCachePersistenceOptions` survives App Service restarts |

## 4.4 Concurrency Model

```mermaid
flowchart LR
    A[Request] --> B[Uvicorn async worker]
    B --> C{Route Handler}
    C -->|Sync Azure SDK call| D[loop.run_in_executor]
    D --> E[ThreadPool default size=cpu*5]
    C -->|aioodbc/SQL| F[asyncio native]
    C -->|httpx| F
    C -->|Spawn scan| G[asyncio.create_task]
    G --> H[_active_tasks set keeps ref]
    H --> I[Semaphore N concurrency cap]
    I --> D
```

- All Azure mgmt SDKs are sync — wrapped via `loop.run_in_executor(None, ...)`
- All DB writes are native async via aioodbc
- Background scan task held in `_active_tasks: set[asyncio.Task]` to prevent GC
- `MAX_CONCURRENT_RESOURCES=50` per-subscription metric semaphore

---

# PART 5 — COMPLETE CODE FLOW (Per Major Request)

## 5.1 `POST /api/scan/start` (Background Scan)

```mermaid
sequenceDiagram
    Browser->>app.py: POST /api/scan/start { steps: [...] }
    app.py->>app.py: get_browser_session()
    app.py->>app.py: verify auth_state.logged_in
    app.py->>app.py: _reset_scan(session)
    app.py->>app.py: asyncio.create_task(_run_scan_background)
    app.py->>_active_tasks: .add(task)
    app.py-->>Browser: 202 { started_at }

    Browser->>app.py: GET /api/scan/stream (SSE)
    par background
        _run_scan_background->>repository.delete_scan_data_for_subscriptions: TRUNCATE rows
        _run_scan_background->>inventory.run_inventory_scan: KQL ResourceContainers+Resources
        _run_scan_background->>metrics.run_metrics_scan: Monitor (3 windows × N metrics × M resources)
        _run_scan_background->>costs.run_costs_scan: Cost Mgmt grouped query
        _run_scan_background->>advisor.run_advisor_scan: Advisor list
        _run_scan_background->>scan_report.generate_scan_report: write MD+JSON+signals
        _run_scan_background->>blob_storage.upload: optional archive
        _run_scan_background->>azure_search.run_indexer: optional refresh
    and stream
        loop every 300ms
            app.py-->>Browser: SSE { status, current_step, new_logs, results }
        end
    end
```

## 5.2 `POST /api/ai/generate` (On-Demand Deep Analysis)

```mermaid
sequenceDiagram
    Browser->>app.py: POST /api/ai/generate
    app.py->>scan_report.generate_scan_report: export from existing DB rows
    scan_report-->>app.py: { files_written, signals_summary }
    app.py->>ai_analyst.run_ai_analysis: load azure_context_latest.md
    ai_analyst->>ai_analyst: _make_client() → Azure OpenAI or OpenAI
    ai_analyst->>OpenAI: ChatCompletion(system + scan MD, json_object)
    OpenAI-->>ai_analyst: { executive_summary, health_score, recs[], roadmap, savings }
    ai_analyst->>FS: write azure_ai_analysis_latest.json
    ai_analyst-->>app.py: result
    app.py-->>Browser: JSON
```

## 5.3 `POST /api/chat/stream` (FinOps Chat)

```mermaid
sequenceDiagram
    Browser->>chat.py: POST /api/chat/stream { provider, messages, model }
    chat.py->>chat.py: _require_auth + ensure_session
    chat.py->>chat.py: _load_signals_payload(selected_subs)
    chat.py->>chat.py: pick stream fn by provider
    alt anthropic
        chat.py->>Anthropic: client.messages.stream(...)
    else azure_openai/openai
        chat.py->>OpenAI: AzureOpenAI / OpenAI streaming
    end
    loop tokens
        Provider-->>chat.py: delta.text
        chat.py-->>Browser: SSE data:{text}\n\n
        Browser->>parseSegments: parse ```chart```/```kpi```
        Browser->>Recharts: render chart inline
    end
```

## 5.4 `POST /api/insights/{category}/analyze` (Category-Scoped)

```mermaid
sequenceDiagram
    Browser->>app.py: POST /api/insights/cost/analyze
    app.py->>ai_insights.run_category_analysis: category=cost
    ai_insights->>ai_insights: _load_signals_payload
    ai_insights->>ai_insights: build_category_context(only cost-keyed signals + advisor[Cost])
    ai_insights->>OpenAI: system=evidence-bound prompt
    OpenAI-->>ai_insights: { summary, confidence, priority_actions[], risks[], evidence_gaps[] }
    ai_insights->>FS: write insights cache
    ai_insights-->>app.py: result
    app.py-->>Browser: JSON
```

---

# PART 6 — AI ARCHITECTURE

## 6.1 Provider Layer

| Provider | Module | Used For |
|---|---|---|
| **Azure OpenAI** | `exporters/ai_analyst.py`, `web/routes/chat.py` | Default for enterprise; gpt-4o-mini deployment |
| **OpenAI Public** | Both above | Fallback; same SDK |
| **Anthropic Claude** | `web/routes/chat.py` | Selected via UI; multi-provider comparison |

Selection rules in `web/routes/chat.py`:

```
normalize_provider() → assert_provider_configured() → _default_model_for_provider()
```

## 6.2 Prompt Architecture

### 6.2.1 Deep Analysis Prompt (`ai_analyst.py`)

- **System**: *"You are a senior Azure cloud architect and FinOps specialist. Return ONLY valid JSON — no markdown fences."*
- **User template**: Full Markdown scan report + strict JSON schema (executive_summary, health_score, recommendations[], optimization_roadmap, risk_highlights).
- `response_format={"type": "json_object"}` (structured output, no parsing risk)
- `temperature=0.3` (low creativity; high consistency)
- `max_tokens=4096`

### 6.2.2 Category Insights Prompt (`ai_insights.py`)

- **System**: *"You MUST answer using ONLY the JSON evidence provided. Never invent resource names, costs, or recommendations not present in the evidence. If evidence is empty for a question, say so explicitly."*
- Each category receives a **bounded slice** of scan data, never the full estate
- Returns: `summary`, `confidence: high|medium|low`, `priority_actions[]`, `risks_if_ignored[]`, `evidence_gaps[]`

### 6.2.3 FinOps Chat System Prompt (`chat.py` + `FinOpsChatPanel.jsx`)

- Mandates **inline fenced ```chart```/```kpi``` blocks** placed immediately after the introducing sentence
- Strict JSON schema per chart type (line, bar, pie, radar)
- Persona: *"You are talking to a Senior Architect at an IT company. Be direct, technical, and specific."*

## 6.3 Context Assembly

| Surface | Context Size | Composition |
|---|---|---|
| Deep Analysis | up to ~400k chars Markdown | Full scan report |
| Category Insights | <30k chars JSON | Only the signal keys relevant to the category + matching Advisor categories |
| Chat | ~50k chars | Signals payload + scoped to `selected_subs` |
| Search-grounded | top 8 hits | Azure AI Search returns blob excerpts; LLM grounds on excerpts |

## 6.4 Hallucination Prevention

| Technique | Where |
|---|---|
| Evidence-bound system prompt | `ai_insights.py:_SYSTEM` |
| Confidence scoring | `confidence: high|medium|low` returned |
| Evidence gap declaration | `evidence_gaps: []` field forced in schema |
| Structured JSON output | `response_format={"type":"json_object"}` |
| Resource name whitelisting | Prompt: *"Use the exact resource names ... from the report"* |
| Per-category data slicing | Prevents cross-domain confabulation |
| Refusal on empty input | Validation in `_load_signals_payload` before call |

## 6.5 Token Economics

| Operation | Approx Tokens | Cost (gpt-4o-mini @ $0.15 in / $0.60 out per 1M) |
|---|---|---|
| Deep Analysis | 6k in + 1k out | ~$0.0015 |
| Category Insights | 2k in + 500 out | ~$0.0006 |
| Chat turn | 3k in + 1k out | ~$0.001 |
| Monthly heavy use (100 scans, 500 chats) | — | **<$2** |

## 6.6 RAG / Search Grounding

- **Index source**: blob-uploaded `azure_context.md` per scan
- **Embedding**: not used on Free F0 tier (keyword only) — saves $$$
- **Search REST API**: `integrations/azure_search.py` (`search_reports`, `run_indexer`, `get_indexer_status`)
- **Indexer cadence**: auto-trigger after blob upload via `AI_SEARCH_AUTO_INDEX=true`

## 6.7 React Chart Pipeline

```
LLM stream → ```chart``` fence
       │
       ▼
parseSegments.js (balanced-brace JSON extractor)
       │
       ▼
normalizeChart() — sanitize axis keys, defaults
       │
       ▼
Recharts (LineChart / BarChart / PieChart / RadarChart) inside FinOpsChatPanel
```

## 6.8 Caching

| Layer | TTL | Reason |
|---|---|---|
| `get_settings()` lru_cache | process | Avoid repeated env parsing |
| `get_credential()` lru_cache | process (cleared on login/logout) | Avoid MSAL re-init |
| Category analysis on disk (`exporters/ai_insights.py:_analysis_cache_path`) | manual invalidation | Avoid repeat LLM spend |
| Chat session in `localStorage` (`chatStorage.js`) | per-browser | Recover after reload |
| MSAL token cache (`/home/.IdentityService`) | hours | Survives App Service restarts |

---

# PART 7 — DATABASE DOCUMENTATION

## 7.1 ER Diagram

```mermaid
erDiagram
    resource_groups ||--o{ resource_inventory : "by name+sub"
    resource_inventory ||--o{ resource_metrics : "by resource_id"
    resource_inventory ||--o{ resource_costs : "by resource_id"
    resource_inventory ||--o{ resource_recommendations : "by resource_id"
    scan_report_index ||--o{ resource_inventory : "soft (scan_id)"

    resource_groups {
        UNIQUEIDENTIFIER id PK
        NVARCHAR resource_group_id UK
        NVARCHAR name
        NVARCHAR subscription_id
        NVARCHAR subscription_name
        NVARCHAR location
        NVARCHAR provisioning_state
        NVARCHAR managed_by
        NVARCHAR_MAX tags_json
        INT resource_count
        DATETIME2 first_seen_at
        DATETIME2 last_scanned_at
    }
    resource_inventory {
        UNIQUEIDENTIFIER id PK
        NVARCHAR resource_id UK
        NVARCHAR name
        NVARCHAR resource_type
        NVARCHAR kind
        NVARCHAR subscription_id
        NVARCHAR subscription_name
        NVARCHAR resource_group
        NVARCHAR location
        NVARCHAR sku_name
        NVARCHAR sku_tier
        NVARCHAR sku_size
        NVARCHAR sku_family
        INT sku_capacity
        NVARCHAR provisioning_state
        NVARCHAR power_state
        NVARCHAR_MAX tags_json
        NVARCHAR_MAX raw_properties_json
        DATETIME2 first_seen_at
        DATETIME2 last_scanned_at
    }
    resource_metrics {
        UNIQUEIDENTIFIER id PK
        NVARCHAR resource_id
        NVARCHAR metric_name
        INT window_days
        DATETIME2 window_start
        DATETIME2 window_end
        NVARCHAR aggregation_interval
        FLOAT avg_value
        FLOAT min_value
        FLOAT max_value
        FLOAT p95_value
        FLOAT total_value
        INT data_points
        NVARCHAR_MAX timeseries_json
        DATETIME2 collected_at
    }
    resource_costs {
        UNIQUEIDENTIFIER id PK
        NVARCHAR resource_id
        NVARCHAR billing_month
        NVARCHAR meter_name
        NVARCHAR service_name
        DECIMAL cost_inr
        DECIMAL cost_usd
        NVARCHAR currency
        FLOAT usage_quantity
        NVARCHAR usage_unit
        DATETIME2 collected_at
    }
    resource_recommendations {
        UNIQUEIDENTIFIER id PK
        NVARCHAR recommendation_id UK
        NVARCHAR subscription_id
        NVARCHAR resource_id
        NVARCHAR category
        NVARCHAR impact
        TEXT short_description
        TEXT solution
        DECIMAL savings_amount
        NVARCHAR savings_currency
        NVARCHAR savings_frequency
    }
    scan_report_index {
        UNIQUEIDENTIFIER id PK
        NVARCHAR scan_id UK
        NVARCHAR storage_path
        NVARCHAR_MAX signal_summary_json
        DATETIME2 generated_at
    }
```

## 7.2 Schema Isolation

All operational tables live in **schema `azscan`** on the **shared `FEAppDB`**. Code never references unqualified `dbo.*`. Implemented via `db/schema.py:qualify()`.

## 7.3 Idempotency via MERGE

PostgreSQL `INSERT … ON CONFLICT DO UPDATE` was replaced by T-SQL `MERGE`:

```sql
MERGE INTO [azscan].[resource_inventory] AS T
USING (VALUES (...)) AS S(resource_id, name, …)
   ON T.resource_id = S.resource_id
WHEN MATCHED THEN UPDATE SET T.name = S.name, …
WHEN NOT MATCHED THEN INSERT (…) VALUES (…);
```

## 7.4 Indexing Strategy

| Table | Index | Purpose |
|---|---|---|
| `resource_inventory` | (subscription_id, resource_group) | Dashboard inventory pagination |
| `resource_inventory` | (resource_type) | Filter dropdown |
| `resource_inventory` | (location) | Filter dropdown |
| `resource_metrics` | (resource_id, metric_name, window_days, window_start) | UQ + JOIN |
| `resource_costs` | (subscription_id) + (billing_month) | Dashboard cost rollups |
| `resource_recommendations` | (impact, category) | Priority sort |

## 7.5 Query Performance Notes

- All `WHERE subscription_id IN :ids` use SQLAlchemy `expanding=True` for safe in-clause binding
- Pagination uses `OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY`
- Cost sorting uses `CASE WHEN cost_inr IS NULL THEN 1 ELSE 0 END, cost_inr DESC` (SQL Server equivalent of `NULLS LAST`)

## 7.6 Transactions & Locking

- Each scanner upserts in batches of 100–200 rows inside a single transaction via `async with get_session()`
- `get_session()` commits on clean exit, rolls back on any exception
- Pool: 10 connections + 20 overflow; pre-ping enabled; recycle every 3600 s
- No long-running transactions; metrics fetch is read-mostly

---

# PART 8 — SECURITY DOCUMENTATION

## 8.1 Authentication

| Path | Mechanism |
|---|---|
| Web — Device Code | `azure.identity.DeviceCodeCredential` (MSAL) |
| Web — Service Principal | Form-posted `tenant_id` / `client_id` / `client_secret` |
| CLI | `ClientSecretCredential` → `AzureCliCredential` fallback chain |
| App Service identity-bound features | Managed Identity (Blob, Search optional) |

Tokens cached via MSAL `TokenCachePersistenceOptions` to `/home/.IdentityService` so App Service restarts don't force re-login.

## 8.2 Session Isolation (Multi-Browser)

```python
COOKIE_NAME = "finops_sid"
COOKIE_MAX_AGE = 60 * 60 * 24 * 7   # 7 days
SESSION_IDLE_TTL = 60 * 60 * 24 * 2 # purge after 48h idle
_current_session_id: ContextVar[Optional[str]]
```

- HttpOnly + Secure cookie issued per browser
- ContextVar-bound session ID for every request
- `BrowserSession` dataclass holds: auth, scan_state, cli_login, credentials
- On logout: `delete_all_scan_data()` truncates ALL operational tables → zero cross-account leakage

## 8.3 Authorization Model

Implicit RBAC delegated to Azure: the **user's Azure roles** decide what they can scan.

| Required Azure Role | For |
|---|---|
| Reader (subscription-level) | Inventory + Metrics + Advisor |
| Billing Reader / Cost Management Reader | Costs |
| Storage Blob Data Contributor | Blob upload (if MI) |
| Search Service Contributor | Indexer trigger |

Dashboard always filters by `auth_state.selected_subs` server-side — UI cannot widen scope.

## 8.4 Secrets Management

| Layer | Mechanism |
|---|---|
| Local | `.env` (gitignored) |
| App Service | App Settings (encrypted at rest, masked in logs) |
| Deploy scripts | `deploy/config.env` chmod 600, gitignored |
| AI keys | Env-only, never written to logs or returned to UI |
| SQL password | Rotated via `deploy/03-sync-db-password.sh` |

## 8.5 Transport & Storage Encryption

- TLS 1.2+ enforced at App Service
- Azure SQL: `Encrypt=yes` + `TrustServerCertificate=no` in production
- Blob Storage: HTTPS-only, AES-256 server-side encryption (Azure default)

## 8.6 OWASP Top-10 Posture

| Risk | Mitigation |
|---|---|
| Injection | All SQL parameterised via SQLAlchemy `text()` + binds; never f-string-interpolated user input |
| Broken Auth | MSAL + HttpOnly cookies + 48h idle expiry |
| Sensitive Data Exposure | Secrets only in env; logs masked |
| XXE / Deserialization | JSON-only; no XML parsers |
| Broken Access Control | Server-side `selected_subs` filtering; logout truncates DB |
| Security Misconfig | TLS + Encrypt=yes defaults; `.env.example` documents safe values |
| XSS | Jinja autoescaping; React text-only rendering; chart JSON sanitised in `normalizeChart` |
| Insecure Deserialization | LLM responses parsed strictly via `json.loads` inside try/except |
| Components w/ Known Vulns | Pinned versions; dependabot-friendly `requirements.txt` |
| Logging Gaps | structlog JSON logs; `bind_scan_context` for traceability |

## 8.7 Audit & Compliance

- Every scan = new row in `scan_report_index` with `generated_at` UTC timestamp
- Blob archive provides immutable historical record
- Logout wipes DB → zero PII residue
- Suitable for SOC2 / ISO 27001 evidence collection (with logging tier-up)

---

# PART 9 — DEVOPS DOCUMENTATION

## 9.1 CI/CD Pipeline (Current — Shell-Based)

```mermaid
flowchart LR
    A[Developer push] --> B{Manual gate}
    B --> C[deploy/01-provision-infra.sh<br/>One-time]
    C --> D[deploy/02-deploy-app.sh<br/>Every change]
    D --> E[zip exclude .venv/.git/.env]
    E --> F[az webapp deploy --src-path]
    F --> G[Oryx pip install]
    G --> H[startup.sh → uvicorn]
    H --> I[curl /api/health/db]
    I --> J{200?}
    J -->|Yes| K[Smoke complete]
    J -->|No| L[az webapp log tail → debug]
```

Upgrade path: wrap in GitHub Actions:
```yaml
- uses: azure/login@v2
- run: ./deploy/02-deploy-app.sh
```

## 9.2 Deploy Script Matrix

| Script | One-time | Idempotent | Purpose |
|---|---|---|---|
| `01-provision-infra.sh` | Yes | Yes | RG + SQL + App Service |
| `02-deploy-app.sh` | No | Yes | zip + Oryx deploy |
| `03-sync-db-password.sh` | No | Yes | Rotate SQL password |
| `04-remove-postgres.sh` | One-shot | — | Delete legacy PG |
| `05-migrate-to-existing-sql.sh` | One-shot | — | Re-point at FEAppDB |
| `06-remove-legacy-sql.sh` | One-shot | — | Delete legacy SQL |
| `07-configure-blob-storage.sh` | One-time | Yes | Provision storage + container |
| `08-provision-ai-search.sh` | One-time | Yes | Search service + index |
| `09-configure-azure-openai.sh` | One-time | Yes | Foundry deployment + env vars |
| `10-configure-anthropic.sh` | One-time | Yes | ANTHROPIC_API_KEY into App Settings |
| `deploy.sh` | No | Yes | Master orchestrator |

## 9.3 Runtime Observability

| Channel | Tool |
|---|---|
| App logs | `az webapp log tail` |
| Structured logs | structlog JSON to stdout |
| Per-scan context | `bind_scan_context(scanner="metrics")` |
| Health endpoints | `/api/health/live`, `/api/health/db` |
| Long-run task ref | `_active_tasks` set |
| SSE health | 300 ms tick with status code |

## 9.4 Disaster Recovery

| Scenario | Recovery |
|---|---|
| App crash | App Service auto-restart |
| DB corruption | Azure SQL automated backups (7-day retention default) |
| Session loss | `web/session_persistence.py` rehydrates from `/home/site/data` |
| MSAL token loss | Re-login via device code |
| Secrets compromise | Rotate via `03-sync-db-password.sh` + Azure Key Vault upgrade |

## 9.5 Scaling Levers

| Lever | Effect |
|---|---|
| App Service B1 → B2/B3 | Vertical scale |
| Scale-out instances | Requires Redis-backed session (TODO) |
| SQL Basic → S1 | Vertical scale; 250 GB capacity |
| Increase `MAX_CONCURRENT_RESOURCES` | Faster metric collection |
| Add cache layer (Redis) | Multi-user web concurrency |

---

# PART 10 — PERFORMANCE

## 10.1 Bottlenecks (Profiled)

| Step | Typical Time (1 sub, 200 resources) | Bound By |
|---|---|---|
| Inventory (Resource Graph) | 5–15 s | Azure API latency |
| Metrics (3 windows × 14 types) | 30–90 s | Azure Monitor throttling + semaphore |
| Costs | 5–10 s | Cost Management API |
| Advisor | 2–5 s | Advisor pagination |
| AI Export (file write) | <1 s | Disk |
| AI Analysis (gpt-4o-mini) | 12–25 s | LLM latency |

## 10.2 Optimisations Already In Place

- **Single KQL** vs per-RG ARM iteration (~50× faster)
- **`asyncio.Semaphore`** caps Monitor concurrency to dodge 429s
- **`@azure_retry_sync`** exponential backoff for transient errors
- **Batched MERGE** writes (100–200 rows per transaction)
- **`pool_pre_ping=True`** prevents stale connection failures
- **`ContextVar` session** — no global mutexes

## 10.3 Latency Budgets

| API | p50 Target | p99 Target |
|---|---|---|
| Page load | <500 ms | <1.5 s |
| `/api/data/summary` | <200 ms | <500 ms |
| `/api/data/inventory` (page) | <300 ms | <800 ms |
| Scan completion (small sub) | <60 s | <120 s |
| AI deep analysis | <20 s | <40 s |

## 10.4 Caching Tiers

| Tier | TTL | Hit Rate Target |
|---|---|---|
| `lru_cache` (settings, credentials) | process | ~99 % |
| MSAL token cache | minutes-hours | ~95 % |
| AI category cache (disk) | manual | varies |
| Browser `localStorage` chat history | per browser | ~100 % |

---

# PART 11 — BUSINESS VALUE

## 11.1 Direct Benefits

1. **Cost transparency** — INR + USD per resource per month
2. **Right-sizing recs** — Underutilised compute (<10 % CPU 30d avg)
3. **Idle resource cleanup** — 0-request web apps, 0-tx storage
4. **AI-driven savings estimates** — INR-quantified roadmap
5. **Multi-stakeholder views** — Cost / Security / Utilization

## 11.2 Operational Benefits

1. Self-serve FinOps for non-portal users (CLI + UI)
2. Single tool fork per client engagement (SI/MSP use)
3. Local-first dev = zero cloud cost for development
4. Multi-browser support for team usage

## 11.3 Productivity Gains

| Activity | Manual Hours | With App | Savings |
|---|---|---|---|
| Monthly cost review | 8 | 0.5 | 7.5 h |
| Idle resource sweep | 6 | 0.25 | 5.75 h |
| Pre-migration audit | 16 | 1 | 15 h |
| Board-deck prep (FinOps) | 4 | 0.5 (PDF export) | 3.5 h |
| **Total / month** | **34 h** | **2.25 h** | **31.75 h** |

## 11.4 ROI Model

Assume an SI analyst at $40/hr × 31.75 h saved/mo = **$1,270 / month / analyst**.
Cost: ~$18/mo infra + ~$2/mo AI = **$20 / month**.

**ROI ≈ 63×** per active analyst.

---

# PART 12 — CLIENT PRESENTATION

## 12.1 Pitch Deck Outline (CIO / CTO / VP Engineering)

1. **Problem**: 15–35 % Azure spend is waste. Manual FinOps is unscalable.
2. **Solution**: One-click scan → AI-grounded recommendations in <2 minutes.
3. **Architecture**: FastAPI + Azure SQL + multi-provider AI. Boring on purpose.
4. **AI Story**: Evidence-bound, multi-provider (Anthropic / Azure OpenAI), refuses to hallucinate.
5. **Scalability**: Stateless web; per-browser isolation; Redis-ready.
6. **Security**: HttpOnly cookies, MSAL tokens, server-side scope enforcement, logout wipes DB.
7. **Business Value**: 31 hrs/analyst/month saved; 63× ROI; <$20/mo infra.
8. **Roadmap**: Multi-cloud (AWS/GCP), Slack/Teams hooks, scheduled scans, RBAC tiers.
9. **Competitive Edge**: Local-first; SI-forkable; inline chart AI chat (unique).
10. **Live Demo Talking Points**:
    - Login with device code on screen
    - Pick 2 subscriptions
    - Watch SSE scan stream
    - Open dashboard
    - Generate AI Analysis → show health score + savings
    - Open chatbot → ask "show me my top 5 cost drivers as a pie chart" → chart renders inline

## 12.2 Expected Questions & Answers

| Q | A |
|---|---|
| Where does the data live? | Customer's own Azure SQL DB; we ship code, not data |
| Does the LLM see customer data? | Yes, but only the scan JSON for the active session. Configurable. |
| Multi-tenancy? | Per-browser session isolation; Redis upgrade for >5 concurrent users |
| Compliance? | SOC2-ready logging tier; tokens via MSAL; wipe-on-logout |
| Lock-in? | No. Postgres-compatible models; deploy scripts portable to AWS RDS |
| Total monthly cost? | ~$18 (Basic SQL + B1 App Service) + AI tokens |
| Roadmap for AWS? | Same scanner pattern; replace Azure SDKs with boto3 |

---

# PART 13 — KNOWLEDGE TRANSFER (KT) DOCUMENT

## 13.1 Day-1 Setup

```bash
git clone <repo>
cd Azure-Scanner-Scripts
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
brew install msodbcsql18         # macOS only
cp .env.example .env             # edit if needed
az login
./start_web.sh                   # boots Docker SQL + uvicorn
open http://localhost:8080
```

## 13.2 Folder Cheat-Sheet

| Folder | If you're working on … |
|---|---|
| `scanners/` | Adding a new Azure data source |
| `exporters/` | Changing AI prompts or report layout |
| `web/app.py` | Adding a new dashboard API |
| `web/routes/chat.py` | Tuning multi-provider chat |
| `db/repository.py` | Adding a new MERGE/upsert |
| `db/sql_helpers.py` | Cross-DB-engine compatibility |
| `frontend/src/components/finops-chat/` | Chart rendering, chat UI |
| `deploy/` | Cloud provisioning |

## 13.3 Coding Standards

- **Async everywhere** in scanners + DB. Sync Azure SDKs wrapped via `run_in_executor`.
- **Type hints** on every public function.
- **`from __future__ import annotations`** at top of every Python file (PEP 563).
- **`structlog.get_logger(__name__)`** instead of `logging`.
- **`@azure_retry_sync(max_attempts=3, wait_min=2)`** on every Azure SDK call.
- **`text(...)` + binds**, never f-string SQL.
- **Schema-qualify** SQL via `qualify("table_name")`.

## 13.4 Common Debug Recipes

| Symptom | Likely Cause | Fix |
|---|---|---|
| `Event loop is closed` | `close_db()` after `asyncio.run()` exit | Call inside the same loop |
| Inventory finds 0 resources | Wrong active subscription | `az account set --subscription <id>` |
| Monitor 401/403 (cross-tenant) | Token tenant mismatch | `_make_monitor_client` already handles it |
| Dashboard "Loading…" forever | JS syntax error (e.g. duplicate `const`) | DevTools console; fix `loadAI()` |
| Cost = 0 | Account lacks Cost Management Reader | Request role |
| SSE never streams | EventSource closed by Cloudflare/proxy | Ensure `X-Accel-Buffering: no` header (already set) |
| `Incorrect syntax near 'rg'` | PostgreSQL syntax in SQL Server | Use `db/sql_helpers.py` |

## 13.5 Test Strategy

- `pytest tests/` — unit tests with mocked Azure SDK responses
- `tests/conftest.py` injects minimal env vars
- 16 test files cover scanners, AI insights, auth, chat, blob, session persistence

## 13.6 Logging

```python
log.info("scan.inventory.start", subscription=sub_id, count=len(resources))
```

JSON output → easily greppable in App Service logs:

```bash
az webapp log tail | grep '"event":"scan.metrics.fetch_error"'
```

---

# PART 14 — REVERSE-ENGINEERING REPORT — EVERY DEPENDENCY

| Library | Version | Why | Alternatives Considered | Pros | Cons |
|---|---|---|---|---|---|
| `fastapi` | 0.138.0 | Async web framework | Flask, Django | Async, OpenAPI, SSE | Younger ecosystem |
| `uvicorn[standard]` | 0.49.0 | ASGI server | Hypercorn, daphne | C bindings, fast | — |
| `jinja2` | 3.1.6 | Server templates | React-only | Zero build, simple | Less interactive |
| `sqlalchemy[asyncio]` | 2.0.31 | ORM + raw SQL | django ORM | DB-agnostic, mature | Steep API |
| `aioodbc` | 0.5.0 | Async ODBC | pymssql sync | True async | Bridges sync ODBC in threadpool |
| `pyodbc` | 5.1.0 | Sync ODBC fallback | — | Microsoft-supported | C extension |
| `pydantic` | 2.10.6 | Validation + settings | dataclasses | Type-safe, fast | Breaking 1→2 |
| `pydantic-settings` | 2.7.1 | `.env` parsing | python-dotenv only | Typed config | New library |
| `structlog` | 24.2.0 | Structured logs | logging stdlib | JSON-first | Convention to learn |
| `tenacity` | 8.3.0 | Retry | manual loops | Declarative | Slight overhead |
| `typer` | 0.12.3 | CLI | click, argparse | Type-driven | Click underneath |
| `rich` | 13.7.1 | Console output | colorama | Tables, spinners | None |
| `httpx` | 0.28.1 | Async HTTP | aiohttp, requests | Async + sync API | New ish |
| `azure-identity` | 1.17.1 | Auth chain | manual MSAL | Official, broad | Heavyweight |
| `azure-mgmt-resourcegraph` | 8.0.0 | KQL queries | per-RG ARM | One call across subs | Sync SDK |
| `azure-mgmt-monitor` | 6.0.2 | Metrics | REST API | Typed | Sync |
| `azure-mgmt-costmanagement` | 4.0.1 | Costs | REST API | Typed | Sync |
| `azure-mgmt-advisor` | 9.0.0 | Recs | REST API | Typed | Sync |
| `azure-storage-blob` | 12.19.0 | Blob upload | REST API | Streaming, SAS | — |
| `openai` | 1.97.1 | OpenAI + Azure OpenAI | LangChain | Lean, official | — |
| `anthropic` | 0.49+ | Claude | LangChain | Native streaming | Smaller models catalog |
| `python-pptx` | 1.0.2 | PPTX export | docx-only | Native pptx | XML internals |
| `reportlab` | 4.2.5 | PDF export | weasyprint | Pure Python | API verbose |
| `matplotlib` | 3.9.2 | Static chart in PDF | plotly | Headless | Heavy |
| `react` | 18.3.1 | Chat island | preact, solid | Ubiquitous | Bundle size |
| `recharts` | 2.15 | Charts | nivo, plotly | SVG, declarative | Limited polar |
| `vite` | 6.0.5 | Build | webpack, esbuild | Fast HMR | New |
| `pytest` + `-asyncio` + `-mock` | 8.2 / 0.23 / 3.14 | Tests | unittest | Fixtures | — |

## 14.1 Why Multi-Provider AI?

- **Customer choice**: enterprise procurement often standardises on one cloud → Azure OpenAI for Microsoft shops
- **Resilience**: if Azure OpenAI hits rate limit, fall back to Anthropic
- **Comparison**: side-by-side quality comparison for the same prompt
- **Cost optimisation**: smaller cheaper models for routine chat; bigger models for deep analysis

---

# PART 15 — CODE QUALITY REVIEW (Principal Engineer Lens)

## 15.1 SOLID Audit

| Principle | Grade | Notes |
|---|---|---|
| **S — Single Responsibility** | A- | Each scanner = one Azure API. Repository = pure CRUD. `ai_insights.py` mixes prompt + chat + cache → split candidate. |
| **O — Open/Closed** | B+ | Adding a new scanner = new file + register in `main.py`. No core changes. |
| **L — Liskov** | A | No deep inheritance; mostly composition. |
| **I — Interface Segregation** | A- | FastAPI dependency injection used minimally. |
| **D — Dependency Inversion** | B | Direct imports of `OpenAI()` / `AzureOpenAI()` — could be behind `AIProvider` ABC. |

## 15.2 Design Patterns Observed

| Pattern | Location | Quality |
|---|---|---|
| Singleton (lru_cache) | settings, credentials | Clean |
| Decorator | tenacity retry | Clean |
| Strategy | AI provider switch in `chat.py` | Could formalise behind ABC |
| Repository | `db/repository.py` | Clean |
| Factory | `_make_monitor_client(tenant_id)` | Clean |
| Adapter | `utils/auth.py` SP→CLI fallback | Clean |
| Observer | SSE stream | Clean |

## 15.3 Code Smells & Recommendations

| Smell | Where | Suggested Fix |
|---|---|---|
| `web/app.py` is 1885 lines | route file | Split into `routes/data.py`, `routes/auth.py`, `routes/scan.py`, `routes/ai.py` |
| Magic strings (`"cost"`, `"compliance_security"`) | category enums | Convert to `enum.Enum` |
| Hardcoded INR↔USD `1/83.5` | scanners/costs.py:41 | Live FX or env var |
| Big `loadAI()` in dashboard.html | JS | Extract `dashboard/ai.js` after a build pipeline |
| Tests don't run Azure live | tests/ | Add a `live=True` flag for nightly integration tests |
| No OpenTelemetry | observability | Add OTLP exporter for App Insights |
| In-memory `_active_tasks` | scaling | Move to Redis Queue (RQ / arq) for multi-instance |
| `loop.run_in_executor(None, ...)` everywhere | scanners | Bound the executor with explicit `ThreadPoolExecutor(max_workers=N)` |

## 15.4 Scalability Improvements

1. **Redis-backed sessions** — true multi-instance App Service
2. **Background task queue** — replace `asyncio.create_task` + `_active_tasks` with arq / RQ
3. **Read-replica for dashboard queries** — protect scan write path
4. **Connection multiplexing** — already pooled, could add PgBouncer/SQL Server Connection Pool tuning
5. **Lazy KQL** — paginate Resource Graph with `top=` for very large estates

## 15.5 Testability Improvements

1. **Inject `AIProvider` ABC** so unit tests don't import openai
2. **Repository protocol** so scanners can be tested without real DB
3. **Time injection** (`now: datetime = None`) for deterministic metrics windows
4. **Snapshot tests** for AI JSON schema responses
5. **Playwright e2e** for the device-code login flow

## 15.6 Maintainability Score Card

| Dimension | Score (1–5) | Notes |
|---|---|---|
| Readability | 4.5 | Excellent docstrings, structured logs |
| Documentation | 4.5 | `DEPLOYMENT_GUIDE.md` + `CLAUDE.md` + this doc |
| Test Coverage | 3 | 16 test files, but Azure live paths mocked |
| Modularity | 4 | Folder structure clear; `web/app.py` too big |
| Tooling | 3.5 | Could add ruff/mypy CI gates |
| Observability | 3 | Structured logs ✓, OTel ✗ |
| Performance | 4 | Async + batched + retries |
| Security | 4 | Session isolation, MSAL, server-side scope |
| Scalability | 3 | Single-instance; Redis upgrade documented |
| Deployability | 4.5 | 10 deploy scripts; idempotent |

## 15.7 Top-5 Recommended Next Steps

1. **Split `web/app.py`** into `web/routes/*.py` (auth, scan, data, ai, reports).
2. **Introduce `AIProvider` ABC** in `exporters/` to formalise multi-provider strategy.
3. **Add Redis-backed session store** for true multi-user concurrency.
4. **Add OpenTelemetry** with App Insights exporter.
5. **Implement scheduled scans** (cron + Function App webhook) so AI insights stay fresh without user action.

---

## APPENDIX A — Route Index (38 routes)

| Method | Path | Handler |
|---|---|---|
| GET | `/` | login page |
| GET | `/subscriptions` | picker |
| GET | `/scan` | live progress |
| GET | `/dashboard` | KPIs + tabs |
| GET | `/metrics` | hierarchical explorer |
| POST | `/api/auth/login-cli/start` | device-code init |
| GET | `/api/auth/login-cli/poll` | device-code poll |
| POST | `/api/auth/login-sp` | service principal |
| POST | `/api/auth/logout` | wipe DB + state |
| GET | `/api/auth/status` | current session |
| GET | `/api/health/live` | liveness |
| GET | `/api/health/db` | DB connectivity |
| POST | `/api/subscriptions/select` | persist selection |
| GET | `/api/scan/permission-check` | RBAC probe |
| POST | `/api/scan/start` | spawn background scan |
| GET | `/api/scan/stream` | SSE progress |
| GET | `/api/scan/status` | snapshot |
| GET | `/api/data/summary` | KPI counts |
| GET | `/api/data/inventory` | paginated resources |
| GET | `/api/data/costs` | top spend |
| GET | `/api/data/recommendations` | Advisor list |
| GET | `/api/data/metrics-tree` | RG→resource→metric hierarchy |
| GET | `/api/data/filter-options` | distinct types & regions |
| GET | `/api/data/resource-groups` | RG list |
| POST | `/api/reports/publish` | blob upload |
| GET | `/api/reports/overview` | latest archive |
| GET | `/api/reports` | paginated index |
| GET | `/api/search/query` | Azure AI Search |
| POST | `/api/search/reindex` | trigger indexer |
| GET | `/api/insights/overview` | 3 category cards |
| GET | `/api/insights/{category}/findings` | scoped findings |
| POST | `/api/insights/{category}/analyze` | LLM deep dive |
| POST | `/api/insights/chat` | category-scoped chat |
| POST | `/api/ai/generate` | full deep analysis |
| GET | `/api/ai/analysis` | cached analysis |
| GET | `/api/ai/status` | signals available? |
| GET | `/api/ai/download/{filename}` | export download |
| POST | `/api/finops-chat/export` | PDF/PPTX |
| GET | `/api/finops-chat/export/download/{filename}` | export download |
| GET | `/api/finops-chat/providers` | list configured LLMs |
| GET | `/api/finops-chat/scan-context` | bootstrap chat |
| POST | `/api/chat/stream` | SSE multi-provider |

## APPENDIX B — File Statistics

- 82 Python files, ~11,500 lines
- 6 HTML templates
- 1 React island (~1,500 lines JSX/JS)
- 16 pytest files
- 10 deploy shell scripts
- 5 operational tables + 1 index table

## APPENDIX C — Code-Review-Graph Knowledge Graph

- 3,005 nodes
- 19,263 edges
- 13 communities (largest: `finops-chat-api` 2083 nodes — the FastAPI + chat surface)
- 375 execution flows detected
- Full architecture wiki at `.code-review-graph/wiki/`

> ⚠️ **Appendix B and C above describe the pre-agentic codebase.** They are kept verbatim for historical reference. See PART 17 below for the current authoritative file/graph statistics.

---

# PART 16 — ENTERPRISE AGENTIC AI LAYER (Phases 1–8)

> **Added:** 2026-06-29 — synchronises this canonical document with the eight-phase agentic platform that was bolted on top of the legacy scanner.
> **Authority:** cross-verified against the rebuilt code-review-graph and `agentic/README.md`.
> **Backward-compatibility contract:** every phase is feature-flagged off by default. Legacy Parts 1–15 above describe the behaviour when `AGENTIC_ENABLED=false`. Setting `AGENTIC_ENABLED=true` activates Part 16 capabilities without touching the legacy surface.

## 16.1 Phase Map

```mermaid
flowchart LR
    L[Legacy scanner<br/>main.py + scanners/] --> P1[Phase 1<br/>Foundation]
    P1 --> P2[Phase 2<br/>Ingestion → Qdrant]
    P2 --> P3[Phase 3<br/>Knowledge Layer<br/>SQL graph + classifier]
    P3 --> P4[Phase 4<br/>Hybrid Retrieval]
    P4 --> P5[Phase 5<br/>Planner Agent]
    P5 --> P6[Phase 6<br/>MCP Gateway]
    P5 --> P7[Phase 7<br/>Recommendations]
    P3 --> P8[Phase 8<br/>Continuous Intelligence]
    P6 -.invoked by.-> P5
```

| # | Name | Purpose | Master flag | Key module | Endpoint root |
|---|---|---|---|---|---|
| 1 | Foundation | Feature-flag plumbing + health/config | `AGENTIC_ENABLED` | `agentic/config.py`, `agentic/routes.py` | `/api/agentic/{health,config}` |
| 2 | Ingestion | Parse → chunk → enrich → embed → Qdrant | `QDRANT_ENABLED` | `agentic/ingestion/pipeline.py` | `/api/agentic/ingest` |
| 3 | Knowledge Layer | Classify, extract resource graph, business metadata, structured recs, append-only history | `AGENTIC_ENABLED` | `agentic/knowledge/pipeline.py` | `/api/agentic/knowledge/*` |
| 4 | Hybrid Retrieval | Vector + keyword + SQL + graph → RRF → rerank → compress | `RETRIEVAL_ENABLED` | `agentic/retrieval/pipeline.py` | `/api/agentic/retrieve` |
| 5 | Planner Agent | Classify → plan → parallel retrieval via MCP → merge | `PLANNER_ENABLED` | `agentic/planner/pipeline.py` | `/api/agentic/planner/*` |
| 6 | MCP Gateway | Generic tool invoke layer with adapters | `MCP_GATEWAY_ENABLED` | `agentic/mcp/gateway.py` | `/api/agentic/mcp/*` |
| 7 | Recommendation Engine | ROI, scoring, exec summaries, code examples | `RECOMMENDATIONS_ENABLED` | `agentic/recommendations/pipeline.py` | `/api/agentic/recommendations/*` |
| 8 | Continuous Intelligence | Snapshots, deltas, trends, lifecycle | `INTELLIGENCE_ENABLED` | `agentic/intelligence/pipeline.py` | `/api/agentic/intelligence/*` |

Per-phase deep dives:
- `agentic/README.md` (phase map authority)
- `agentic/knowledge/README.md`
- `docs/RETRIEVAL_ENGINE.md`
- `docs/PLANNER_AGENT.md`
- `docs/MCP_GATEWAY.md`
- `docs/RECOMMENDATION_ENGINE.md`
- `docs/CONTINUOUS_INTELLIGENCE.md`
- `docs/DEVELOPER_ONBOARDING.md` ← canonical KT doc
- `docs/AGENTIC_PHASES_QUICKREF.md`

## 16.2 Updated System Architecture (post-agentic)

```mermaid
graph TB
    subgraph Client
        Browser["Browser<br/>Jinja + React FinOpsChatPanel"]
        CLI["CLI: typer"]
    end

    subgraph "Web Tier"
        Uv["uvicorn / FastAPI<br/>web/app.py"]
        Mid["Session middleware<br/>web/browser_session.py"]
        AGR["agentic/routes.py<br/>41 endpoints"]
        CHR["web/routes/chat.py<br/>7 endpoints"]
    end

    subgraph "Legacy Services"
        SCN["scanners/<br/>inventory · metrics · costs · advisor"]
        EXP["exporters/<br/>scan_report · ai_analyst · ai_insights · blob"]
        AISC["AI Insights<br/>exporters/ai_insights.py"]
    end

    subgraph "Agentic Services"
        ING["Phase 2 Ingestion<br/>agentic/ingestion/"]
        KN["Phase 3 Knowledge<br/>agentic/knowledge/"]
        RET["Phase 4 Retrieval<br/>agentic/retrieval/"]
        PL["Phase 5 Planner<br/>agentic/planner/"]
        MCP["Phase 6 MCP Gateway<br/>agentic/mcp/"]
        RCM["Phase 7 Recommendations<br/>agentic/recommendations/"]
        INT["Phase 8 Intelligence<br/>agentic/intelligence/"]
    end

    subgraph "Data Tier"
        SQL[("Azure SQL — azscan schema<br/>11 tables")]
        Q[("Qdrant Cloud<br/>finops_scan_reports")]
        BL[("Blob Storage<br/>scan reports")]
        AIS[("Azure AI Search<br/>keyword leg")]
        FS["scan_exports/*.md|*.json"]
    end

    subgraph "External LLMs"
        AOAI["Azure OpenAI"]
        ANT["Anthropic"]
        OAI["OpenAI"]
    end

    Browser --> Uv
    CLI --> SCN
    Uv --> Mid --> AGR
    Uv --> CHR
    AGR --> ING & KN & RET & PL & MCP & RCM & INT
    SCN --> SQL
    EXP --> FS
    EXP -.AGENTIC_AUTO_INGEST.-> ING
    ING --> Q
    ING -.KNOWLEDGE_AUTO_BUILD.-> KN
    KN --> SQL
    KN -.INTELLIGENCE_AUTO_CAPTURE.-> INT
    RET --> Q
    RET --> SQL
    RET --> AIS
    PL --> MCP
    MCP --> RET
    PL --> AOAI & ANT & OAI
    CHR --> PL
    AISC --> AOAI
    BL --> AIS
```

## 16.3 Critical Demo Flow — Agentic FinOps Chat

`POST /api/finops-chat/agentic-stream` is THE demo endpoint.

```mermaid
sequenceDiagram
    participant FE as FinOpsChatPanel.jsx
    participant API as web/routes/chat.py::finops_agentic_stream
    participant ROUTE as agentic/planner/chat_routing.py::route_chat_query
    participant PLAN as agentic/planner/pipeline.py::run_planner
    participant MCP as agentic/mcp/gateway.py::MCPGateway.invoke
    participant RET as agentic/retrieval/pipeline.py::run_retrieval
    participant LLM as Anthropic | Azure OpenAI

    FE->>API: POST messages + provider
    API->>ROUTE: classify → ChatRoutePlan
    API-->>FE: SSE "routing" (legs chosen)
    API->>PLAN: PlannerRequest(chat_mode=True)
    PLAN->>MCP: invoke retrieval.vector / .sql / .keyword / .graph
    MCP->>RET: leg-by-leg
    RET-->>MCP: hits
    MCP-->>PLAN: tool results
    PLAN-->>API: PlannerResult (hits + confidence)
    API-->>FE: SSE "tool_trace" + "tool_done" + "meta"
    API->>LLM: _astream_with_resilience(enhanced_system, messages)
    LLM-->>API: tokens (with ```chart``` / ```kpi``` fences)
    API-->>FE: SSE content_block_delta
    Note over API,LLM: 429 → cross-provider fallback<br/>Total fail → evidence fallback
    API-->>FE: SSE "actions" + [DONE]
```

## 16.4 Updated Folder Structure (overrides Part 4.1)

```
agentic/                              ← NEW (Phases 1–8, ~84 Python files)
├── __init__.py
├── config.py                         Feature-flag status helpers (single source of truth)
├── routes.py                         41 FastAPI endpoints under /api/agentic/*
├── ingestion/                        Phase 2 — parser, chunker, enricher, embedder, qdrant_store, pipeline
├── knowledge/                        Phase 3 — categories, classifier, relationships, business_metadata,
│                                                versions, models, store, pipeline (+ README.md)
├── retrieval/                        Phase 4 — vector_search, keyword_search, sql_search, graph_search,
│                                                hybrid, rrf, reranker, compressor, evidence, confidence,
│                                                citations, prompt_builder, llm_answer, pipeline
├── planner/                          Phase 5 — classifier, capabilities, execution_plan, task_graph,
│                                                coordinator, merge, metrics, pipeline, chat_routing
├── mcp/                              Phase 6 — gateway, registry, models, retrieval_tools, metrics
│   └── adapters/                                base, filesystem, azure_sql, github, azure_cli
├── recommendations/                  Phase 7 — categories, enricher, roi, scoring, code_examples,
│                                                executive, sources, pipeline
└── intelligence/                     Phase 8 — snapshot, delta, trends, lifecycle, executive,
                                                domains, models, store, pipeline

docs/                                 ← NEW phase docs
├── RETRIEVAL_ENGINE.md
├── PLANNER_AGENT.md
├── MCP_GATEWAY.md
├── RECOMMENDATION_ENGINE.md
├── CONTINUOUS_INTELLIGENCE.md
├── DEVELOPER_ONBOARDING.md           ← canonical KT
└── AGENTIC_PHASES_QUICKREF.md        ← one-pager

deploy/11-configure-agentic-poc.sh    ← NEW: single command POC flip

web/routes/chat.py                    ← EXTENDED: added /api/finops-chat/agentic-stream
                                                 + cross-provider resilience helpers

frontend/                             ← NEW: React FinOps Chat panel
└── src/components/finops-chat/       FinOpsChatPanel.jsx + parseSegments.js + 4 helpers
```

## 16.5 Resilience Patterns (overrides Part 8 Security)

The legacy security model is unchanged. Add to it:

| Pattern | Where | Trigger |
|---|---|---|
| Cross-provider LLM fallback | `web/routes/chat.py::_astream_with_resilience` | 429 on primary → secondary if configured |
| Evidence-only fallback | `web/routes/chat.py::_format_evidence_fallback` | Both LLM providers fail but planner hits exist |
| Per-leg degrade | `agentic/retrieval/pipeline.py` | Keyword/SQL/Graph leg unreachable → skip that leg, mark warning |
| MCP timeout + retry | `agentic/mcp/gateway.py::MCPGateway.invoke` | `MCP_INVOKE_TIMEOUT_SECONDS`, `MCP_MAX_RETRIES` |
| Embeddings auto-recreate | `agentic/ingestion/qdrant_store.py::ensure_collection` | Dim mismatch when switching providers |
| Knowledge build wrapped in try/except | `agentic/ingestion/pipeline.py` post-upsert hook | Never fails the ingestion |

## 16.6 Feature-flag matrix (overrides Part 5.1 of legacy)

See **Appendix D** below for the full list. The complete list is also in `docs/DEVELOPER_ONBOARDING.md` Part E.

---

# PART 17 — UPDATED ROUTE INDEX + GRAPH + DATA STORES

## 17.1 Authoritative Route Index (89 routes)

> Replaces Appendix A "38 routes". Current count: **42 legacy/dashboard + 41 agentic + 7 chat ≈ 90 active routes** (verified by FastAPI OpenAPI walk after `app.include_router` for both `agentic.routes.router` and `web.routes.chat.router`).

### Legacy + dashboard (unchanged)
| Method | Path | Purpose |
|---|---|---|
| GET | `/`, `/subscriptions`, `/scan`, `/dashboard`, `/metrics` | Jinja pages |
| `*` | `/api/auth/*` | Login (device-code + SP), poll, status, logout |
| GET | `/api/health/{live,db}` | Liveness + DB connectivity |
| POST | `/api/subscriptions/select` | Persist selection |
| GET | `/api/scan/permission-check` | RBAC probe |
| POST | `/api/scan/start` | Spawn background scan |
| GET | `/api/scan/{stream,status}` | SSE progress + snapshot |
| GET | `/api/data/{summary,inventory,costs,recommendations,metrics-tree,filter-options,resource-groups}` | Dashboard data |
| POST | `/api/reports/publish` · GET `/api/reports[,/overview]` | Blob report archive |
| GET | `/api/search/query` · POST `/api/search/reindex` | Azure AI Search |
| `*` | `/api/insights/*` | Legacy AI Insights (3 categories + chat) |
| `*` | `/api/ai/*` | Legacy single-shot AI Analyst (generate, analysis, status, download) |

### Agentic — Phase 1 Foundation
| Method | Path |
|---|---|
| GET | `/api/agentic/health` |
| GET | `/api/agentic/config` |

### Agentic — Phase 2 Ingestion
| Method | Path |
|---|---|
| POST | `/api/agentic/ingest` |
| GET | `/api/agentic/ingest/status` |

### Agentic — Phase 3 Knowledge
| Method | Path |
|---|---|
| GET | `/api/agentic/knowledge/categories` |
| POST | `/api/agentic/knowledge/build` |
| GET | `/api/agentic/knowledge/status` |
| GET | `/api/agentic/knowledge/relationships` |
| GET | `/api/agentic/knowledge/recommendations` |
| GET | `/api/agentic/knowledge/versions[/{resource_id}]` |

### Agentic — Phase 4 Retrieval
| Method | Path |
|---|---|
| POST | `/api/agentic/retrieve` |
| GET | `/api/agentic/retrieve/{status,health}` |

### Agentic — Phase 5 Planner
| Method | Path |
|---|---|
| POST | `/api/agentic/planner/{run,plan}` |
| GET | `/api/agentic/planner/{domains,status,health,diagnostics}` |

### Agentic — Phase 6 MCP Gateway
| Method | Path |
|---|---|
| GET | `/api/agentic/mcp/tools` |
| POST | `/api/agentic/mcp/invoke` |
| GET | `/api/agentic/mcp/{status,health}` |
| POST | `/api/agentic/chat` (planner-driven; thin wrapper) |

### Agentic — Phase 7 Recommendations
| Method | Path |
|---|---|
| POST | `/api/agentic/recommendations/generate` |
| GET | `/api/agentic/recommendations[/{categories,executive-summary,status,health}]` |

### Agentic — Phase 8 Intelligence
| Method | Path |
|---|---|
| POST | `/api/agentic/intelligence/snapshots/capture` |
| GET | `/api/agentic/intelligence/snapshots` |
| POST | `/api/agentic/intelligence/compare` |
| GET | `/api/agentic/intelligence/{trends,metrics/historical,lifecycle,status,health}` |
| POST | `/api/agentic/intelligence/{lifecycle/update,executive-summary}` |

### FinOps Chat (`web/routes/chat.py`)
| Method | Path | Path |
|---|---|---|
| POST | `/api/chat/stream` | Legacy direct-LLM stream |
| POST | **`/api/finops-chat/agentic-stream`** | **Demo path — planner + MCP + resilience** |
| GET | `/api/finops-chat/agentic-status` | Whether agentic stack is on |
| GET | `/api/finops-chat/providers` | List configured LLMs |
| GET | `/api/finops-chat/scan-context` | Slim chat context |
| POST | `/api/finops-chat/export` | PDF / PPTX |
| GET | `/api/finops-chat/export/download/{filename}` | Download |

## 17.2 Authoritative Data Stores

See PART 8 (security) + Part D in `docs/DEVELOPER_ONBOARDING.md`. Eleven SQL tables in `azscan` schema (legacy 6 + Phase 3 × 3 + Phase 8 × 2), one Qdrant collection (`finops_scan_reports`), optional Blob + AI Search.

## 17.3 Authoritative Graph Statistics (current rebuild)

| Metric | Value |
|---|---|
| Files in graph | 176 (Python + JS + bash) |
| Nodes | 3,336 |
| Edges | 21,322 |
| Communities | 14 (igraph absent → file-based) |
| Execution flows | 483 |
| Largest community | `finops-chat-api` (2,097 — agentic merged due to coarse community detection) |
| `agentic/` Python files in graph | 84 |
| Frontend files in graph | 7 |
| Test files for agentic | `test_agentic_phase{1..8}.py` + `test_chat_routing.py` |
| Wiki location | `.code-review-graph/wiki/` |

## 17.4 Appendix D — Feature-Flag Matrix (overrides earlier defaults)

| Flag | Default | POC (`deploy/11`) | Where consumed |
|---|---|---|---|
| `AGENTIC_ENABLED` | false | true | every `/api/agentic/*` |
| `AGENTIC_AUTO_INGEST_AFTER_SCAN` | false | true | `exporters/scan_report.py` |
| `KNOWLEDGE_AUTO_BUILD_AFTER_INGEST` | false | true | `agentic/ingestion/pipeline.py` |
| `QDRANT_ENABLED` | false | true | `agentic/ingestion/qdrant_store.py`, `agentic/retrieval/vector_search.py` |
| `QDRANT_URL`, `QDRANT_API_KEY`, `QDRANT_COLLECTION` | — | from `.env` | `agentic/ingestion/qdrant_store.py` |
| `QDRANT_VECTOR_SIZE` | 1536 | 1536 (or matches embeddings dim) | auto-recreate on mismatch |
| `EMBEDDINGS_PROVIDER` | auto | fastembed (POC default) | `agentic/ingestion/embedder.py` |
| `EMBEDDINGS_MODEL` | text-embedding-3-small | BAAI/bge-small-en-v1.5 | same |
| `AZURE_OPENAI_EMBEDDING_ENDPOINT` | — | optional override | same |
| `MCP_GATEWAY_ENABLED` | false | true | `agentic/mcp/gateway.py` |
| `MCP_ENABLED_ADAPTERS` | filesystem,azure_sql,github,azure_cli | filesystem,azure_sql,azure_cli (POC) | `agentic/mcp/__init__.py` |
| `MCP_FILESYSTEM_ROOT` | scan_exports | scan_exports | adapter sandbox |
| `MCP_AZURE_CLI_ALLOWLIST` | account,group,resource,monitor,storage,sql,advisor | same | adapter safety |
| `MCP_INVOKE_TIMEOUT_SECONDS` | 60 | 90 | gateway |
| `MCP_MAX_RETRIES` | 2 | 2 | gateway |
| `PLANNER_ENABLED` | false | true | `/api/agentic/planner/*` + agentic chat |
| `PLANNER_DEFAULT_PROVIDER` | azure_openai | azure_openai | `agentic/planner/pipeline.py` |
| `PLANNER_MAX_PARALLEL_TASKS` | 8 | 4 | coordinator semaphore |
| `PLANNER_SUBQUERY_ENABLED` | true | true | classifier |
| `RETRIEVAL_ENABLED` | false | true | `/api/agentic/retrieve` + planner legs |
| `RETRIEVAL_{KEYWORD,SQL,GRAPH,RERANK,GENERATE_ANSWER}_ENABLED` | mixed | all true | per leg in `pipeline.py` |
| `RETRIEVAL_VECTOR_TOP_K` | 15 | 15 | vector leg |
| `RETRIEVAL_KEYWORD_TOP_K` | 8 | 8 | keyword leg |
| `RETRIEVAL_SQL_TOP_K` | 10 | 10 | sql leg |
| `RETRIEVAL_RERANK_TOP_N` | 12 | 12 | reranker |
| `RETRIEVAL_RRF_K` | 60 | 60 | rrf |
| `RETRIEVAL_MAX_CONTEXT_TOKENS` | 6000 | 6000 | compressor |
| `RETRIEVAL_LLM_PROVIDER` | azure_openai | azure_openai | llm_answer |
| `RECOMMENDATIONS_ENABLED` | false | true | `/api/agentic/recommendations/*` |
| `RECOMMENDATIONS_AUTO_ATTACH_PLANNER` | false | true | `agentic/planner/pipeline.py::_should_attach_recommendations` |
| `RECOMMENDATIONS_AUTO_ATTACH_RETRIEVAL` | false | true | `agentic/retrieval/pipeline.py::_should_attach_recommendations` |
| `INTELLIGENCE_ENABLED` | false | true | `/api/agentic/intelligence/*` |
| `INTELLIGENCE_AUTO_CAPTURE_SNAPSHOT` | false | true | post-knowledge-build hook |

---

*End of document — synchronised with rebuilt code-review-graph on 2026-06-29. Suitable for delivery to enterprise client documentation review boards. For the canonical onboarding doc, see `docs/DEVELOPER_ONBOARDING.md`.*
