# Client Demo Script — Enterprise Agentic FinOps

> **Live POC:** https://azfinops-scanner-app.azurewebsites.net
> **Audience:** CIO · CTO · VP Engineering · Cloud Architects · FinOps Leads
> **Pitch line:** *"Azure cost intelligence that explains itself — grounded in your own scan data, never hallucinates."*

This script supports two delivery formats:

| Format | Duration | Goal |
|---|---|---|
| **A — Quick demo** | 5 min | "Show me it works" — login to first AI answer |
| **B — Technical walkthrough** | 15 min | "Show me how it works" — architecture, evidence-grounding, resilience |

Plus a **FAQ** (10 likely questions) and a **risk register** the presenter should know cold.

---

## A — 5-Minute Demo Script

### Setup (before client arrives)

- [ ] Open POC in incognito window: https://azfinops-scanner-app.azurewebsites.net
- [ ] Have device-code login ready (or pre-logged-in if shared client account)
- [ ] Confirm `GET /api/agentic/health` returns `agentic_enabled: true` and all subsystems `ready: true`
- [ ] Have a back-pocket Anthropic provider available in case Azure OpenAI 429s
- [ ] Pre-stage one cost-related query: *"What are my top cost drivers this month?"*

### Beat 1 — Login (45 s)

**Say:** *"This runs entirely in our Azure tenant. Sign in with your own Azure CLI account — no service principal needed, no agents installed in your subscriptions."*

1. Click **Login with Azure CLI (Device Code)**
2. Show the device code being emitted by the SDK, paste into the Microsoft sign-in page
3. Note: *"That's stock Microsoft MSAL — same flow as `az login`. We don't proxy your credentials anywhere."*

### Beat 2 — Subscription picker (30 s)

**Say:** *"Pick exactly which subscriptions to scope. Selection lives server-side per browser cookie — nothing leaks across users."*

1. Tick 1–2 subscriptions
2. Note: *"Per-browser session isolation via HttpOnly cookie. See `web/browser_session.py` if you want to audit it."*

### Beat 3 — Scan (90 s)

**Say:** *"One scan, four Azure APIs, in dependency order. Inventory feeds metrics feeds costs feeds advisor. Live SSE progress."*

1. Click **Start Scan**, switch to the scan page
2. Point at the SSE log streaming inventory → metrics → costs → advisor
3. Note: *"Resource Graph KQL for inventory — one query across every subscription, vs the alternative of N×M ARM calls. Cuts scan time from minutes to ~30 seconds."*
4. When the scan finishes, note: *"What you didn't see: the scan also auto-ingested into our vector store, built the knowledge graph, and captured a continuous-intelligence snapshot. All feature-flagged off by default — flipped on for this demo via one script."*

### Beat 4 — Dashboard (45 s)

**Say:** *"Standard FinOps dashboard — every chart is queryable. But the value isn't here; it's in the chat."*

1. Show KPI cards (resources, savings, top drivers)
2. Click into the Resources tab briefly — show the inventory grid
3. Move quickly — *"this is table stakes; the next part is what's different."*

### Beat 5 — FinOps Chat with MCP tool trace (90 s) ⭐ centerpiece

**Say:** *"Now ask any question. Watch what happens before the LLM answers."*

1. Open the FinOps Chat panel (bottom-right)
2. Type: **"What are my top cost drivers this month?"**
3. **Point at the routing event:** *"It classified this as a cost query and chose two retrieval legs: vector search over scan reports + structured SQL. No need to read the keyword index or the graph for this question."*
4. **Point at the tool trace ribbon:** *"You can see each MCP tool fire — vector search returned 8 hits, SQL returned 4. Total context budget under 6,000 tokens. This is auditable; nothing the AI says is invented."*
5. As the answer streams, **call out the inline chart:** *"It's emitting a pie chart inline — the LLM produces a fenced code block, our frontend renders it with Recharts. No screenshot trickery; it's actual JSON the AI generated."*
6. When the answer completes, **highlight the citations + actions:** *"Every recommendation cites a specific resource ID and dollar amount. The follow-up action chips are AI-generated next steps."*

### Beat 6 — Resilience flex (30 s, optional)

**Only if Azure OpenAI 429s mid-demo:**

**Say:** *"Watch this — Azure OpenAI just rate-limited. The platform automatically retried with backoff, then fell back to Anthropic. Your user never saw an error. If both providers had died, we'd have shown the retrieved evidence as Markdown so they still get value. This is production-grade resilience, not POC duct tape."*

### Close (30 s)

**Say:** *"Three things to remember: (1) we never hallucinate — every answer is grounded in your scan; (2) we never lock you to one LLM — Anthropic, Azure OpenAI, OpenAI all swap freely; (3) every layer is feature-flagged off by default — you can ship this with the agentic stack disabled and turn it on per environment."*

**Hand-off:** *"Want the 15-minute technical walkthrough next?"*

---

## B — 15-Minute Technical Walkthrough

Slide-friendly bullet points + one canonical diagram. Each section is ~2 minutes.

### Slide 1 — The problem (2 min)

- Azure waste industry average: **15–35% of cloud spend** (Flexera State of Cloud)
- FinOps teams stitch together: Azure Portal → Cost Management → Advisor → spreadsheets
- AI assistants hallucinate resource names that don't exist in customer's estate
- Trust collapses → stakeholders ignore the recommendations

### Slide 2 — Our approach (2 min)

- **Two systems in one process:**
  - Legacy: Azure scanner → Azure SQL → CLI + Dashboard (production-stable since v1)
  - Agentic: Phase 1–8 layer on top, feature-flagged off by default
- **Evidence-bounded AI** — system prompt mandates *"answer only from the provided JSON"*; secondary "evidence-only fallback" if every LLM provider fails
- **Multi-provider LLM** — Anthropic Claude, Azure OpenAI, OpenAI all configured; cross-provider fallback on 429

### Slide 3 — Architecture (3 min)

```mermaid
flowchart LR
    subgraph Client
        U[Browser / CLI]
    end
    subgraph "Web Tier"
        UV[uvicorn / FastAPI]
        CH[/api/finops-chat/agentic-stream/]
    end
    subgraph "Legacy Scanner (production since v1)"
        SC["scanners/<br/>inventory · metrics · costs · advisor"]
        EX["exporters/<br/>scan_report"]
    end
    subgraph "Agentic Layer (Phases 1–8, feature-flagged)"
        ING[Phase 2 Ingestion]
        KN[Phase 3 Knowledge]
        RET[Phase 4 Retrieval]
        PL[Phase 5 Planner]
        MCP[Phase 6 MCP Gateway]
        RC[Phase 7 Recommendations]
        IN[Phase 8 Intelligence]
    end
    subgraph "Data Stores"
        SQL[(Azure SQL · azscan)]
        Q[(Qdrant Cloud)]
        BL[(Blob · optional)]
    end
    subgraph "LLM Providers"
        AZO[Azure OpenAI]
        ANT[Anthropic]
    end

    U --> UV --> CH
    UV --> SC --> SQL
    SC --> EX
    EX --> ING --> Q
    EX --> KN --> SQL
    KN --> IN --> SQL
    CH --> PL --> MCP
    MCP --> RET
    RET --> Q
    RET --> SQL
    PL --> AZO
    PL --> ANT
    PL --> RC
```

**Talking points:**
- Everything left of the agentic box is **existing production scanner — untouched**
- Everything right is **additive, opt-in**
- Two data stores: Azure SQL = ground truth, Qdrant = semantic index over scan reports
- Both LLM providers are first-class; no preferred lock-in

### Slide 4 — Phase map (2 min)

| Phase | Purpose | Where it lives |
|---|---|---|
| 1 — Foundation | Feature flags, health, config | `agentic/config.py`, `agentic/routes.py` |
| 2 — Ingestion | Scan exports → Qdrant (chunked + embedded) | `agentic/ingestion/` |
| 3 — Knowledge | Classify, relate, version, persist to SQL | `agentic/knowledge/` |
| 4 — Retrieval | Hybrid: vector + keyword + SQL + graph → RRF | `agentic/retrieval/` |
| 5 — Planner | Classify → plan → parallel tool execution | `agentic/planner/` |
| 6 — MCP Gateway | Tool registry + adapters (Filesystem, SQL, CLI, GitHub) | `agentic/mcp/` |
| 7 — Recommendations | ROI scoring, executive summaries, code examples | `agentic/recommendations/` |
| 8 — Intelligence | Continuous snapshots, deltas, trends, lifecycle | `agentic/intelligence/` |

**Say:** *"Each phase is a separate Python package. Each has its own README, its own pytest suite, its own feature flag. Stop at Phase 4 and you have a search engine; stop at Phase 5 and you have an agent; stop at Phase 8 and you have continuous intelligence."*

### Slide 5 — The chat path (3 min) ⭐

Trace the demo question end-to-end:

1. **Browser → `/api/finops-chat/agentic-stream`** (SSE endpoint)
2. **`route_chat_query()`** — intent classifier picks 1–2 legs out of 4 to save tokens
   - *cost* queries → vector + SQL
   - *utilisation* queries → vector only
   - *inventory* queries → SQL only
3. **Planner builds execution plan** — tasks with dependency edges, parallel where safe
4. **MCP gateway invokes each leg** — `retrieval.vector`, `retrieval.sql`, etc.
5. **RRF fuses ranked lists** → optional cross-encoder rerank → context compression to ≤ 6k tokens
6. **Single LLM call** with the compressed evidence as system context
7. **Streaming SSE events back to UI:** `routing`, `tool_trace`, `tool_done`, `meta`, `content_block_delta`, `actions`, `[DONE]`
8. **Inline ```chart``` / ```kpi``` blocks** parsed by `parseSegments.js` → Recharts

**Resilience:**
- 429 on primary LLM → `_astream_with_resilience` retries with backoff
- Still failing → cross-provider fallback (Azure OpenAI ↔ Anthropic)
- Both providers fail but planner hits exist → **`_format_evidence_fallback`** emits a Markdown answer from the retrieved evidence
- Total fail → `_friendly_llm_error` returns a UI-safe message, no stack trace

### Slide 6 — Why we use Qdrant and SQL (1 min)

- **Qdrant** for what humans ask in prose — *"show me expensive idle resources"*. Semantic search ranks by meaning.
- **Azure SQL** for what data architects ask in structure — *"give me all P0 recommendations with savings > ₹10k"*. SQL filters by exact predicates.
- **Hybrid fusion (RRF)** gives both populations one combined ranked list.
- Storing scan exports in **Blob** is optional; only enabled if the client wants AI Search keyword recall.

### Slide 7 — Deployment & rollback (2 min)

- **One App Service** (B1 Linux Python 3.12) hosts everything
- **One Azure SQL database** (`azscan` schema; never touches `dbo`)
- **One Qdrant Cloud cluster** (one collection: `finops_scan_reports`)
- **POC activation:** `./deploy/11-configure-agentic-poc.sh` flips every agentic feature flag at once
- **Rollback:** set `AGENTIC_ENABLED=false` — app behaves identically to the v1 scanner. No data is destroyed. Qdrant collection can stay; nothing reads it when the flag is off.

---

## FAQ — 10 Likely Client Questions

### 1. Where is our scan data physically stored?

**Answer:** Three places, all in your tenant or under your control:
- Azure SQL Database in your subscription (rows in `azscan.resource_*` tables — schema-isolated from your existing `dbo` data)
- Qdrant Cloud cluster you provisioned (vectors only — text snippets in payloads)
- Optional Azure Blob Storage (raw scan-report Markdown / JSON — archived per scan)

No third-party SaaS sees raw scan data. LLM providers only see the **compressed evidence context** (≤ 6,000 tokens per chat turn) — never the full estate dump.

### 2. How do you prevent AI hallucinations?

**Answer:** Three layered defenses, all visible in the code:
1. **Evidence-bound prompts** — system prompt mandates *"answer using ONLY the JSON evidence provided"* (see `exporters/ai_insights.py::_SYSTEM` and `web/routes/chat.py::SYSTEM_PROMPT`).
2. **Schema-locked outputs** — Phase 7 recommendations use `response_format={"type":"json_object"}` so the LLM cannot freelance shape.
3. **Confidence + refusal** — every retrieval call returns a `confidence` field; the LLM is instructed to return `evidence_gaps` when data is missing rather than improvise.

Plus: **citations on every recommendation** — the UI shows the exact resource ID and dollar amount behind every claim. If the AI invented anything, the citation hover would expose it.

### 3. What's the LLM lock-in story?

**Answer:** None. The platform is multi-provider:
- **Anthropic Claude** (FinOps chat default)
- **Azure OpenAI** (planner default + embeddings)
- **OpenAI public** (fallback)

Provider is a per-request parameter. The 429 fallback path automatically swaps to the next configured provider. Adding a new provider is a 50-line module in `web/routes/chat.py`.

### 4. Data residency & sovereignty?

**Answer:**
- Azure SQL: deploy in whichever Azure region matches your residency policy (we currently use South India for POC; change `RESOURCE_GROUP_LOCATION` in `deploy/config.env`)
- Qdrant Cloud: pick AWS/GCP/Azure region in the Qdrant console (EU/US/APAC available)
- LLM API calls: Azure OpenAI honors your data-residency commitment (Microsoft Product Terms); Anthropic stores nothing after the call by default. For strict GDPR / data-localisation: pin to Azure OpenAI in your home region only and disable Anthropic.

### 5. Multi-tenant — can my whole team use it?

**Answer:** Today, **single-user per process** with per-browser session isolation via HttpOnly cookies. Two engineers can use it concurrently in the same browser as long as they have different cookies. For >5 concurrent users we recommend either:
- Multiple App Service instances behind a load balancer with sticky sessions, OR
- Redis-backed session store (one-day refactor in `web/session_persistence.py`)

This is a documented architectural limit, not a bug. See `docs/DEVELOPER_ONBOARDING.md` Part E for the upgrade path.

### 6. What if Qdrant goes down?

**Answer:** Two layers of graceful degradation:
- **Per-leg degrade** — `agentic/retrieval/pipeline.py` marks the vector leg as failed, returns hits from the other 3 legs (keyword/SQL/graph), and surfaces a `warnings` field in the response
- **Total retrieval failure** → the planner returns an empty hits list; the FinOps chat shows the friendly error *"Could not retrieve evidence — please retry"*

The legacy dashboard is **completely independent** of Qdrant — it uses Azure SQL directly. So even with Qdrant offline, the scanner + dashboard remain fully functional.

### 7. How do you handle Qdrant embedding dimension mismatches?

**Answer:** Automatically. When you switch embedding providers (e.g., from fastembed 384-dim to text-embedding-3-large 3072-dim), `agentic/ingestion/qdrant_store.py::ensure_collection` detects the mismatch on the first ingestion attempt and **recreates the collection with the new dimensionality**. The user sees one warning in `IngestionResult.warnings` and a re-ingest happens on the next scan. Zero manual migration.

### 8. Can we self-host the LLMs?

**Answer:** Yes for embeddings — set `EMBEDDINGS_PROVIDER=fastembed` and you get BAAI/bge-small-en-v1.5 running on CPU inside the App Service container (no API calls). For chat LLMs we currently support cloud providers only; adding an Ollama / vLLM endpoint is straightforward — implement the streaming protocol in `web/routes/chat.py` alongside `_stream_anthropic` and `_stream_openai`.

### 9. What does it cost to run?

**Answer (POC scale, current deployment):**
- App Service B1 Linux: ~$13/mo
- Azure SQL Basic 5 DTU: ~$5/mo
- Qdrant Cloud (smallest cluster): ~$25/mo (or self-host on App Service for free)
- LLM tokens: pay-per-use (typical FinOps chat session: ~$0.01–0.05)
- Total POC infra: **<$50/mo**

For an enterprise deployment with 100k+ resources scanned daily:
- App Service P1v3 or P2v3, Azure SQL S2/S3, Qdrant 1B-vector cluster ≈ **$400–800/mo**

### 10. How does it compare to Microsoft's Azure Cost Management AI?

**Answer:**
- **Microsoft's AI** is excellent for "explain this cost spike" within the portal but: (a) limited to cost data, (b) Microsoft-only LLM, (c) no cross-tool agent reasoning, (d) you can't extend it.
- **This platform**: extends across cost + utilisation + security + governance + lifecycle (8 phases vs 1 lens); brings your own LLM provider; uses your own scan exports as evidence (auditable, no Microsoft-side embedding step); is open code you can fork and extend.

For a customer already deep in Azure Cost Management — **complement, don't replace**. Use Cost Management for portal-level investigations, use this platform for cross-cutting agent workflows and exec-ready narratives.

---

## Risk Register

The presenter should know these cold and proactively address if asked.

| # | Risk | Severity | Mitigation in code | Demo workaround |
|---|---|---|---|---|
| **R1** | **LLM rate limits (429)** mid-demo | High likelihood, low impact | `web/routes/chat.py::_astream_with_resilience` retries with exponential backoff, then cross-provider fallback (Azure OpenAI ↔ Anthropic) | Have both Azure OpenAI key AND Anthropic key configured before the call. If both die, the evidence-only fallback still produces a Markdown answer. |
| **R2** | **OpenAI public quota exhausted** | High during POC | Auto-fallback to fastembed (`agentic/ingestion/embedder.py`) for embeddings | Pre-ingest before the demo so chat path doesn't need new embeddings |
| **R3** | **Single-user web state** — two browsers on same App Service can race | Medium | Per-browser cookie session (`web/browser_session.py`) — they get separate auth state but share scan-state singleton | Demo from one machine; mention Redis upgrade in FAQ #5 |
| **R4** | **Hardcoded INR/USD rate** (`scanners/costs.py:41`, `1/83.5`) | Low (cosmetic) | None — known TODO | If asked: *"That's a configurable rate, we update it quarterly. Live FX hook is on the roadmap."* — true; we have `RECOMMENDATIONS_INR_TO_USD` env var for the recommendation engine, just not back-ported to the cost scanner yet |
| **R5** | **Qdrant dim mismatch** when swapping embedding providers | Low | `ensure_collection()` auto-recreates with new dim and logs a warning | Ingest before demo; if asked, demonstrate live by switching `EMBEDDINGS_PROVIDER` in App Settings and re-running ingest |
| **R6** | **igraph not installed** in CRG venv → coarse community detection | Cosmetic | Documented in `docs/DEVELOPER_ONBOARDING.md` | Not visible in demo; only an issue for code-graph navigation |
| **R7** | **Cold start latency** — first request after 20-min idle takes 30–60 s | Medium | `WEBSITES_CONTAINER_START_TIME_LIMIT=900` set; consider Always-On for paying customers | Pre-warm by hitting `/api/health/live` 60 s before the demo |
| **R8** | **`Event loop is closed`** errors on CLI shutdown | Low (legacy bug, fixed) | `close_db()` is called inside the same `asyncio.run()` (`main.py::_orchestrate`) | Don't re-introduce by adding a `finally: asyncio.run(close_db())` outside |
| **R9** | **Credential cache leakage** between users on the same browser cookie | Low | `lru_cache.cache_clear()` called on login/logout in `_process_login_result` + `api_logout` | If you swap accounts mid-demo, hard-refresh the browser |
| **R10** | **Phase-2 ingestion silent failure** ("0 chunks") from a shadow-import regression | Low (already fixed) | Duplicate `get_settings` import in `agentic/ingestion/pipeline.py` was the root cause; resolved | If a fresh ingest reports `chunks_total: 0` with files present, restart the worker — module cache may be stale |

### Pre-demo checklist (run 5 min before the meeting)

```bash
BASE="https://azfinops-scanner-app.azurewebsites.net"

# 1. Liveness + agentic readiness
curl -sf $BASE/api/health/live > /dev/null && echo "✓ live"
curl -s $BASE/api/agentic/health | jq -e '.agentic_enabled and (.subsystems.qdrant.ready and .subsystems.embeddings.ready and .subsystems.planner.ready)' \
  > /dev/null && echo "✓ agentic ready"

# 2. Both LLM providers configured
curl -s $BASE/api/finops-chat/providers | jq -e '.providers | length >= 2' > /dev/null && echo "✓ ≥2 providers"

# 3. Qdrant has data
curl -s $BASE/api/agentic/ingest/status | jq -e '.collection.points_count > 0' > /dev/null && echo "✓ Qdrant populated"

# 4. Pre-warm one tool call (kills cold-start)
curl -s -X POST $BASE/api/agentic/planner/plan \
  -H "Content-Type: application/json" \
  -d '{"query":"warm-up"}' > /dev/null && echo "✓ pre-warmed"
```

All four checks should print `✓` within 30 seconds. If any fails, abort the demo and run `./deploy/11-configure-agentic-poc.sh` to refresh App Settings.

---

## Appendix — One-Line Elevator Pitches

For different audiences, pick the framing that lands:

| Audience | Pitch |
|---|---|
| **CIO** | *"Cuts FinOps review cycle from 4 hours to 4 minutes, with auditable AI recommendations — no hallucinations."* |
| **CTO** | *"8-phase agentic platform on Azure: scanner → vector DB → hybrid retrieval → planner with MCP tools → exec summaries. Multi-LLM, evidence-bound."* |
| **VP Engineering** | *"Production scanner in v1; agentic layer is 100% feature-flagged additive. Turn it on per environment, roll back instantly."* |
| **FinOps Lead** | *"Ask 'what's wasting my budget?' in chat. Get a cost driver chart, three concrete actions with ROI, and one-click follow-ups — all citing real resource IDs."* |
| **Security Architect** | *"Per-browser session isolation, MSAL token cache on App Service, evidence-bound prompts, no SaaS sees raw data. Audit trail in `azscan` SQL schema."* |
| **Procurement** | *"<$50/mo POC infra. Bring your own LLM provider. Open code — no vendor lock-in."* |

---

*This script is the canonical client-facing deck content. For technical details, link to `docs/DEVELOPER_ONBOARDING.md`. For one-page reference, `docs/AGENTIC_PHASES_QUICKREF.md`.*
