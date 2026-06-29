# `agentic/knowledge/` — Enterprise Knowledge Layer

> **Phase:** 3
> **Status:** Production-ready, fully feature-flagged, backward-compatible with Phases 1 + 2.
> **Default state:** Inert. Knowledge tables are created on first use; nothing fires unless an endpoint is hit or `AGENTIC_AUTO_INGEST_AFTER_SCAN` + `KNOWLEDGE_AUTO_BUILD_AFTER_INGEST` are both true.

The Knowledge Layer is **the reasoning substrate** that sits between raw scan data and any future retrieval / planner / agent. It turns flat vector chunks into a **typed graph of business-aware resources**.

---

## 1. Module-by-module explanation

### `categories.py` — Enterprise category taxonomy
Defines the 9 canonical lenses your platform exposes:

| Slug | Title | Priority |
|---|---|---|
| `executive_summary` | Executive Summary | 5 (highest) |
| `cost_optimization` | Cost Optimization | 10 |
| `security` | Security | 15 |
| `compliance` | Compliance | 20 |
| `devops` | DevOps | 25 |
| `architecture` | Architecture (fallback) | 30 |
| `performance` | Performance | 35 |
| `governance` | Governance | 40 |
| `business` | Business | 45 |

Each `CategoryDef` carries keywords, breadcrumb hints, Advisor-category mapping, and Phase-2 `signal_category` mapping so the classifier can score from multiple signals.

### `classifier.py` — `DocumentClassifier`
Deterministic, rule-based, zero LLM cost. Combines five scoring inputs per category:
1. Breadcrumb hint match (weight 4.0)
2. Advisor category match (3.0)
3. Phase-2 signal match (3.0)
4. Body-keyword hits, capped at 5 (1.0 each)
5. Title-keyword match (2.0)

Returns a `Classification(primary, secondary[], confidence ∈ [0,1], scores, reasons[])`. Confidence falls below `min_confidence_for_specific` → fallback to `architecture`. Configuration knobs live in `ClassifierConfig`.

### `relationships.py` — `RelationshipExtractor` + edge helpers
Emits a directed graph of resources:

- **Structural** — parsed from every Azure `resource_id`:
  Subscription → ResourceGroup → Resource
- **Referential** — walked from `raw_properties` JSON:
  VM → NIC, VM → Disk, NIC → PublicIP, NIC → NSG, NIC → Subnet,
  App → AppServicePlan, SQL DB → SQL Server, PrivateEndpoint → target
- **Operational** — `cost_edges()` and `advisor_edges()` produce
  Resource → CostRollup and Resource → AdvisorRecommendation links.

All edges are `ResourceEdge(source_id, source_type, target_id, target_type, rel_type, scan_id, properties)`.

### `business_metadata.py` — `BusinessMetadataExtractor`
Turns one resource row into a 14-field `BusinessMetadata`:

| Field | Source | Notes |
|---|---|---|
| business_domain | tag | |
| environment | tag → name regex | canonicalised to production/staging/test/development/demo |
| criticality | tag → env inference | critical / high / medium / low / unknown |
| business_unit / application / owner / department / cost_center | tag | |
| compliance_framework | tag (CSV split) | |
| security_score (0-100) | advisor + name heuristics | 100 = safe |
| risk_score (0-100) | signals + provisioning state + cost | 100 = high risk |
| business_impact | derived from criticality + cost | high/medium/low |
| estimated_monthly_inr | cost rollup | |
| recommendation_priority | derived from risk + impact | P0/P1/P2/P3 |
| confidence_score | weighted average of source reliability | 0-1 |
| sources | per-field provenance map | for audit |

### `recommendations.py` — `RecommendationBuilder` + `EnterpriseRecommendation`
Unifies three upstream sources into one 23-field structured record:

- `from_signals(signals_dict)` — Phase-2 pre-computed signals
- `from_advisor(advisor_rows)` — Azure Advisor SQL rows
- `from_ai_analysis(analysis_json)` — LLM Analyst output

Every output carries: problem, business/technical/cost/security/compliance impacts, implementation steps, rollback steps, estimated INR/USD savings, priority (P0/P1/P2/P3), category, confidence, effort, timeline, evidence array, scan_id, tags.

### `models.py` — SQLAlchemy ORM (additive only)
Three new tables in `azscan` schema:

| Table | Purpose | Unique key |
|---|---|---|
| `resource_relationships` | Directed graph edges | (scan_id, source_id, rel_type, target_id) |
| `resource_history` | Append-only per-scan snapshots | (scan_id, resource_id) |
| `enterprise_recommendations` | Structured recommendations | (scan_id, rec_id) |

No existing table touched.

### `store.py` — `KnowledgeStore`
Repository over the three tables. `ensure_tables()` creates them with `IF NOT EXISTS` so it can run safely on every startup. Writes are scoped per `scan_id` with delete-then-insert semantics for relationships and recommendations; `resource_history` is append-only across scan_ids.

### `versions.py` — `VersionStore`, `ResourceVersion`, `ResourceTrend`
Read-side helpers over `resource_history`:
- `list_scan_ids()` — every scan that has history
- `history(resource_id)` — chronological versions of one resource + computed scan-to-scan diffs

### `pipeline.py` — Orchestrator
`run_knowledge_pipeline(scan_id, subscription_ids)`:

1. `KnowledgeStore.ensure_tables()`
2. Load inventory + cost rollups + advisor rows + signals JSON + AI analysis JSON
3. For each resource — classify, extract business metadata, build snapshot
4. Extract structural + referential + operational edges
5. Build recommendations from signals + advisor + AI
6. Persist history (append), relationships + recommendations (replace by scan_id)
7. Return `KnowledgeRunResult` and cache for `/status`

---

## 2. Architecture diagram

```mermaid
flowchart LR
    subgraph "Phase 2 (Ingestion)"
        P2chunks["Markdown / JSON\nscan_exports/*"]
        P2qdrant[("Qdrant\nfinops_scan_reports\nv2 payload")]
    end

    subgraph "Phase 3 — Enterprise Knowledge Layer"
        CL[DocumentClassifier]
        REL[RelationshipExtractor]
        BIZ[BusinessMetadataExtractor]
        REC[RecommendationBuilder]
        PIP{run_knowledge_pipeline}
        STORE[KnowledgeStore]
        VER[VersionStore]
    end

    subgraph "SQL Server (azscan schema)"
        T1[(resource_inventory)]
        T2[(resource_costs)]
        T3[(resource_recommendations)]
        N1[(resource_relationships)]
        N2[(resource_history)]
        N3[(enterprise_recommendations)]
    end

    subgraph "API"
        E1[GET /api/agentic/knowledge/categories]
        E2[GET /api/agentic/knowledge/relationships]
        E3[GET /api/agentic/knowledge/recommendations]
        E4[GET /api/agentic/knowledge/versions]
        E5[GET /api/agentic/knowledge/versions/{rid}]
        E6[POST /api/agentic/knowledge/build]
    end

    P2chunks --> CL
    CL -->|adds enterprise_category v2| P2qdrant

    T1 --> PIP
    T2 --> PIP
    T3 --> PIP
    PIP --> CL
    PIP --> REL
    PIP --> BIZ
    PIP --> REC
    PIP --> STORE
    STORE --> N1
    STORE --> N2
    STORE --> N3

    N1 --> E2
    N2 --> VER --> E4
    N2 --> E5
    N3 --> E3
    PIP --> E6
    CL --> E1
```

## 3. Resource graph example

```mermaid
graph LR
    SUB((Subscription)) -- CONTAINS --> RG[Resource Group]
    RG -- CONTAINS --> VM[Virtual Machine]
    VM -- USES_NIC --> NIC[Network Interface]
    VM -- HAS_DISK --> DISK[Managed Disk]
    NIC -- HAS_PUBLIC_IP --> PIP[Public IP]
    NIC -- IN_SUBNET --> SUBNET[Subnet]
    NIC -- PROTECTED_BY_NSG --> NSG[Network Security Group]
    VM -- HAS_COST --> COST[#cost rollup]
    VM -- HAS_RECOMMENDATION --> ADV[Advisor Rec]

    classDef compute fill:#0ea5e9,color:#fff
    classDef network fill:#10b981,color:#fff
    classDef storage fill:#8b5cf6,color:#fff
    classDef ops fill:#f59e0b,color:#fff
    class VM,DISK compute
    class NIC,PIP,SUBNET,NSG network
    class COST,ADV ops
```

## 4. Classification flow

```mermaid
sequenceDiagram
    participant Pipeline
    participant Classifier
    participant Categories
    participant Output

    Pipeline->>Classifier: classify(text, title, breadcrumbs, advisor, signal)
    loop for each of 9 categories
        Classifier->>Categories: breadcrumb_hint match?
        Classifier->>Categories: advisor_category match?
        Classifier->>Categories: signal_category match?
        Classifier->>Categories: keyword match in body (capped)
        Classifier->>Categories: title keyword?
        Categories-->>Classifier: weighted score
    end
    Classifier->>Output: primary, secondary[], confidence, scores, reasons
    Note over Classifier,Output: Confidence < threshold → fallback to "architecture"
```

## 5. Recommendation lifecycle

```mermaid
flowchart TB
    subgraph Sources
        S1[Phase 2 signals JSON]
        S2[Advisor SQL]
        S3[AI Analysis JSON]
    end
    subgraph Builder
        RB[RecommendationBuilder]
        ER[EnterpriseRecommendation\n23 fields]
    end
    subgraph Storage
        SQL[(enterprise_recommendations\nazscan)]
    end
    subgraph APIs
        A1[GET /knowledge/recommendations]
        A2[Future: planner agent tool]
    end

    S1 --> RB
    S2 --> RB
    S3 --> RB
    RB --> ER
    ER -- replace_recommendations --> SQL
    SQL --> A1
    SQL --> A2
```

## 6. Backward compatibility guarantees

| Aspect | Guarantee |
|---|---|
| Phase 1 endpoints | Unchanged. |
| Phase 2 ingestion | Unchanged when `KNOWLEDGE_AUTO_BUILD_AFTER_INGEST=false`. When true, a try/except hook runs — failures never propagate. |
| Qdrant payload | New fields (`enterprise_category`, `payload_schema_version=2`) are OPTIONAL. Phase 2 readers ignore them. Old v1 chunks still searchable. |
| SQL schema | 3 new tables in `azscan` schema only — created with `IF NOT EXISTS`. The existing 5 operational tables and any `dbo.*` are untouched. |
| Existing tests | All 124 Phase 1 + 2 tests still pass alongside the 25 new Phase 3 tests (149 total). |
| Rollback | Drop the 3 new tables → set `AGENTIC_ENABLED=false` → behaviour identical to Phase 2. |

## 7. Verification recipe

```bash
# All tests (no network required for unit tests)
.venv/bin/python -m pytest tests/test_agentic_phase3.py -v

# Live pipeline on your real SQL DB
.venv/bin/python -c "import asyncio; from agentic.knowledge.pipeline import run_knowledge_pipeline; \
    print(asyncio.run(run_knowledge_pipeline(scan_id='verify-001')).to_dict())"

# HTTP endpoints (server running on :8080)
curl -s http://localhost:8080/api/agentic/knowledge/categories | jq '.categories | length'         # 9
curl -s 'http://localhost:8080/api/agentic/knowledge/relationships?rel_type=CONTAINS&limit=5' | jq
curl -s 'http://localhost:8080/api/agentic/knowledge/recommendations?priority=P1&limit=5' | jq
curl -s 'http://localhost:8080/api/agentic/knowledge/versions' | jq
```

## 8. What comes next (Phase 4)

The Knowledge Layer is the **substrate** for Hybrid Retrieval. Once retrieval lands, it will combine:

1. Vector search over Qdrant (already in place)
2. Keyword search over Azure AI Search (existing integration)
3. **Graph-walk** queries over `resource_relationships` for relational expansion
4. **Filter by enterprise_category** for category-scoped answers
5. **Filter by priority / risk_score** for executive-scoped answers

Phase 5 (Planner Agent) then uses both retrieval AND the knowledge graph as tools.
