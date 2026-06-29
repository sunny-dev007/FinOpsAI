# Enterprise Hybrid Retrieval Engine — Phase 4

> **Status:** Production-ready, fully feature-flagged, backward-compatible with Phases 1–3.  
> **Default state:** OFF (`RETRIEVAL_ENABLED=false`). Existing scanner, dashboard, AI Insights, and FinOps Chat behave exactly as before until you opt in.

The Hybrid Retrieval Engine fuses **four evidence legs** — Qdrant vectors, Azure AI Search keywords, Azure SQL structured rows, and the Enterprise Knowledge Graph — into a single evidence-bounded context suitable for Claude / GPT.

---

## 1. Architecture

```mermaid
flowchart TB
    subgraph Input
        Q[User Question]
    end

    subgraph "Phase 4 — Retrieval Pipeline"
        I[Intent Detection]
        F[Metadata Filters]
        V[Qdrant Vector Search]
        K[Azure AI Search]
        S[Azure SQL Search]
        G[Knowledge Graph BFS]
        RRF[Reciprocal Rank Fusion]
        CE[Cross-Encoder Reranker]
        C[Context Compression]
        EV[Evidence Validation]
        CF[Confidence Score]
        CI[Citation Builder]
        PB[Enterprise Prompt Builder]
        LLM[Claude / GPT — optional]
    end

    Q --> I --> F
    F --> V
    F --> K
    F --> S
    F --> G
    V --> RRF
    K --> RRF
    S --> RRF
    G --> RRF
    RRF --> CE --> C --> EV --> CF --> CI --> PB --> LLM
    PB --> A[Answer + Citations + Metrics]
    LLM --> A
```

---

## 2. Sequence diagram — `POST /api/agentic/retrieve`

```mermaid
sequenceDiagram
    autonumber
    actor Client
    participant API as FastAPI /api/agentic/retrieve
    participant CFG as agentic/config
    participant PIP as retrieval/pipeline
    participant INT as intent + filters
    participant V as vector_search
    participant K as keyword_search
    participant S as sql_search
    participant G as graph_search
    participant RRF as rrf
    participant RR as reranker
    participant OUT as citations + prompt

    Client->>API: POST { query, filters... }
    API->>CFG: retrieval_status()
    alt not ready
        API-->>Client: 503 { enabled: false }
    end
    API->>PIP: run_retrieval(request)
    PIP->>INT: detect_intent + build_filters
    par parallel legs
        PIP->>V: embed_query → Qdrant ANN
        PIP->>K: search_reports()
        PIP->>S: inventory + costs + recs SQL
        PIP->>G: BFS over resource_relationships
    end
    V-->>PIP: vector hits
    K-->>PIP: keyword hits
    S-->>PIP: sql hits
    G-->>PIP: graph hits
    PIP->>RRF: reciprocal_rank_fusion()
    PIP->>RR: cross-encoder rerank (fastembed)
    PIP->>PIP: compress + validate + confidence
    PIP->>OUT: citations + enterprise prompt
    opt generate_answer=true
        PIP->>OUT: LLM answer (Claude/GPT)
    end
    PIP-->>API: RetrievalResult
    API-->>Client: 200 JSON
```

---

## 3. Module map

| Module | Responsibility |
|---|---|
| `models.py` | Request/result dataclasses |
| `intent.py` | Rule-based query classification (Phase 3 classifier) |
| `filters.py` | Merge request + intent into metadata filters |
| `vector_search.py` | Qdrant ANN with payload filters |
| `keyword_search.py` | Azure AI Search adapter |
| `sql_search.py` | `resource_inventory`, `resource_costs`, `enterprise_recommendations` |
| `graph_search.py` | BFS over `resource_relationships` |
| `rrf.py` | Reciprocal Rank Fusion |
| `hybrid.py` | Public RRF export |
| `reranker.py` | fastembed cross-encoder (`BAAI/bge-reranker-base`) |
| `compressor.py` | tiktoken budget compression |
| `evidence.py` | Grounding validation + gap detection |
| `confidence.py` | high / medium / low confidence scoring |
| `citations.py` | Numbered citation objects |
| `prompt_builder.py` | Evidence-bounded enterprise prompt |
| `llm_answer.py` | Optional Claude / GPT answer generation |
| `metrics.py` | Per-run + cumulative counters |
| `pipeline.py` | End-to-end orchestrator |

---

## 4. API endpoints

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/agentic/retrieve` | Run hybrid retrieval pipeline |
| `GET` | `/api/agentic/retrieve/status` | Last run + cumulative metrics |
| `GET` | `/api/agentic/retrieve/health` | Retrieval subsystem readiness |

Existing endpoints unchanged. `GET /api/agentic/health` now includes `subsystems.retrieval`.

---

## 5. Feature flags

| Flag | Default | Purpose |
|---|---|---|
| `RETRIEVAL_ENABLED` | `false` | Master switch for retrieval |
| `RETRIEVAL_KEYWORD_ENABLED` | `true` | Azure AI Search leg |
| `RETRIEVAL_SQL_ENABLED` | `true` | Azure SQL leg |
| `RETRIEVAL_GRAPH_ENABLED` | `true` | Knowledge graph leg |
| `RETRIEVAL_RERANK_ENABLED` | `true` | Cross-encoder reranking |
| `RETRIEVAL_GENERATE_ANSWER_ENABLED` | `false` | LLM answer on retrieve |
| `RETRIEVAL_RRF_K` | `60` | RRF constant |
| `RETRIEVAL_*_TOP_K` | various | Per-leg limits |

Also requires: `AGENTIC_ENABLED=true`, `QDRANT_ENABLED=true`, embeddings configured.

---

## 6. Request example

```bash
curl -s -X POST http://localhost:8080/api/agentic/retrieve \
  -H "Content-Type: application/json" \
  -d '{
    "query": "What are my top cost drivers and idle web apps?",
    "subscription_ids": ["a06001b5-a47c-44ac-b403-8be695f05440"],
    "top_k": 15,
    "rerank": true,
    "compress": true,
    "generate_answer": false
  }' | jq
```

---

## 7. Prerequisites

1. Scan completed → `scan_exports/*_latest.*` exist  
2. `POST /api/agentic/ingest` (or `AGENTIC_AUTO_INGEST_AFTER_SCAN=true`)  
3. Optional: `POST /api/agentic/knowledge/build` for graph leg  
4. Optional: Azure AI Search indexed for keyword leg  

---

## 8. Backward compatibility

| Aspect | Guarantee |
|---|---|
| Phases 1–3 | Unchanged |
| Default flags OFF | Zero behavior change |
| Qdrant write path | Unchanged; read path added additively |
| Existing tests | All pass alongside new Phase 4 tests |
| Rollback | Set `RETRIEVAL_ENABLED=false` → 503 on retrieve; delete `agentic/retrieval/` only if reverting code |

---

## 9. Verification

```bash
.venv/bin/python -m pytest tests/test_agentic_phase4.py -v
.venv/bin/python -m pytest tests/test_agentic_phase1.py tests/test_agentic_phase2.py tests/test_agentic_phase3.py -v
curl -s http://localhost:8080/api/agentic/retrieve/health | jq
```

---

## 10. Production logging

Structured events (structlog):

- `retrieval.vector.done`, `retrieval.keyword.done`, `retrieval.sql.done`, `retrieval.graph.done`
- `retrieval.reranker.done`, `retrieval.compressor.done`
- `retrieval.pipeline.done` / `retrieval.pipeline.failed`
- `qdrant.search.done`

---

## 11. Metrics

`GET /api/agentic/retrieve/status` returns:

- `last_run` — most recent pipeline snapshot  
- `cumulative_metrics.total_runs`, `total_errors`, `leg_counts`  

Per-run metrics on each response: `metrics.elapsed_seconds`, leg hit counts, `compressed_tokens`.
