# Enterprise Recommendation Engine

> **Phase 7** — transforms technical findings into business-ready recommendations.
> **Default state:** `RECOMMENDATIONS_ENABLED=false`. Existing APIs unchanged unless opted in.

---

## Overview

The Recommendation Engine sits **above** the Knowledge Layer and consumes:

| Source | Input |
|---|---|
| `enterprise_recommendations` (SQL) | Phase 3 knowledge pipeline output |
| Retrieval / Planner hits | Evidence from hybrid search |
| Azure Advisor (via knowledge builder) | Normalised upstream |

It produces **structured business recommendations** with ROI, scoring, executive summaries, and automation examples.

---

## Architecture

```mermaid
flowchart TB
    subgraph Sources
        SQL[(enterprise_recommendations)]
        HITS[Retrieval / Planner hits]
        KNOW[Knowledge EnterpriseRecommendation]
    end

    subgraph "Phase 7 — Recommendation Engine"
        ENR[Enricher]
        ROI[ROI Calculator]
        SCR[Scoring Engine]
        CODE[Code Examples]
        EXEC[Executive Summary]
        PIPE[pipeline.py]
    end

    subgraph Consumers
        API["/api/agentic/recommendations/*"]
        PLN[Planner optional attach]
        RET[Retrieval optional attach]
    end

    SQL --> ENR
    HITS --> ENR
    KNOW --> ENR
    ENR --> ROI --> SCR --> PIPE
    ENR --> CODE
    PIPE --> EXEC
    PIPE --> API
    PIPE --> PLN
    PIPE --> RET
```

---

## Recommendation Object

Every recommendation includes:

| Field | Description |
|---|---|
| `recommendation_id` | Stable ID |
| `category` | FinOps, Security, Compliance, DevOps, Governance |
| `technical_finding` | Raw technical issue |
| `business_impact` | Structured impact (business/cost/security/compliance) |
| `estimated_monthly_savings_*` | INR and USD |
| `estimated_annual_savings_*` | Computed via ROI calculator |
| `implementation_complexity` | Low / Medium / High |
| `priority` | P0–P3 |
| `confidence` | 0–1 |
| `prerequisites` | Pre-change checklist |
| `implementation_steps` | Step-by-step guide |
| `rollback_plan` | Reversal steps |
| `validation_steps` | Post-change verification |
| `references` | Microsoft docs links |
| `code_examples` | Terraform/Bicep, Azure CLI, PowerShell (when applicable) |
| `score` | Composite ranking score |

---

## Sequence — Generate Recommendations

```mermaid
sequenceDiagram
    participant Client
    participant API as /recommendations/generate
    participant PIPE as pipeline
    participant SQL as Azure SQL
    participant ENR as enricher
    participant SCR as scoring

    Client->>API: POST { scan_id, category?, limit? }
    API->>PIPE: run_recommendation_engine()
    PIPE->>SQL: load enterprise_recommendations
    PIPE->>ENR: from_enterprise_rec()
    ENR->>SCR: rank_recommendations()
    PIPE->>PIPE: generate_executive_summary()
    PIPE-->>Client: { recommendations[], executive_summary }
```

---

## Package Map

```
agentic/recommendations/
├── models.py          BusinessRecommendation, ExecutiveSummary
├── categories.py      Slug → business category mapping
├── enricher.py        EnterpriseRecommendation / hits → business object
├── roi.py             Monthly/annual savings, payback
├── scoring.py         Composite priority score
├── code_examples.py   IaC + CLI + PowerShell snippets
├── executive.py       Board-ready rollup
├── sources.py         SQL + hit loaders
├── pipeline.py        Orchestrator
└── metrics.py         Cumulative counters
```

---

## HTTP Endpoints

| Method | Path | Description |
|---|---|---|
| `POST` | `/api/agentic/recommendations/generate` | Full engine run |
| `GET` | `/api/agentic/recommendations` | List from SQL (filtered) |
| `GET` | `/api/agentic/recommendations/categories` | Business categories |
| `GET` | `/api/agentic/recommendations/executive-summary` | Rollup for scan |
| `GET` | `/api/agentic/recommendations/status` | Last run + metrics |
| `GET` | `/api/agentic/recommendations/health` | Health probe |

---

## Planner / Retrieval Integration

Opt-in only — backward compatible:

```json
POST /api/agentic/planner/run
{ "query": "...", "include_recommendations": true }

POST /api/agentic/retrieve
{ "query": "...", "include_recommendations": true }
```

Or enable auto-attach via env:

```
RECOMMENDATIONS_AUTO_ATTACH_PLANNER=true
RECOMMENDATIONS_AUTO_ATTACH_RETRIEVAL=true
```

Response gains optional fields: `recommendations[]`, `executive_summary`.

---

## Feature Flags

| Variable | Default | Purpose |
|---|---|---|
| `RECOMMENDATIONS_ENABLED` | `false` | Master switch |
| `RECOMMENDATIONS_MAX_PER_RUN` | `50` | Cap per request |
| `RECOMMENDATIONS_MIN_CONFIDENCE` | `0.3` | Filter threshold |
| `RECOMMENDATIONS_INR_TO_USD` | `0.011976` | FX for ROI |
| `RECOMMENDATIONS_AUTO_ATTACH_PLANNER` | `false` | Auto-enrich planner output |
| `RECOMMENDATIONS_AUTO_ATTACH_RETRIEVAL` | `false` | Auto-enrich retrieval output |

---

## Rollback Strategy

1. Set `RECOMMENDATIONS_ENABLED=false` — all endpoints return 503; planner/retrieval omit new fields.
2. No database migrations — reads existing `enterprise_recommendations` table only.
3. Remove auto-attach flags if enrichment causes latency issues.

---

## Production Readiness Checklist

- [ ] Run knowledge pipeline so `enterprise_recommendations` is populated
- [ ] Set `RECOMMENDATIONS_ENABLED=true`
- [ ] Tune `RECOMMENDATIONS_MIN_CONFIDENCE` for your estate
- [ ] Update `RECOMMENDATIONS_INR_TO_USD` periodically
- [ ] Monitor `/api/agentic/recommendations/health`
- [ ] Enable auto-attach only after latency baseline established
- [ ] Run `pytest tests/test_agentic_phase7.py` in CI
- [ ] Verify planner/retrieval responses unchanged when flag off

---

## Related Docs

- [Knowledge Layer](../agentic/knowledge/README.md)
- [Planner Agent](./PLANNER_AGENT.md)
- [Hybrid Retrieval Engine](./RETRIEVAL_ENGINE.md)
