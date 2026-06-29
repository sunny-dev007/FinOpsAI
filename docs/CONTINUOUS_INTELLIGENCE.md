# Continuous Intelligence Engine

> **Phase 8** — historical scan intelligence, deltas, trends, and recommendation lifecycle.
> **Default state:** `INTELLIGENCE_ENABLED=false`. No changes to existing subsystems.

---

## Overview

The Continuous Intelligence Engine builds on Phase 3 `resource_history` and `enterprise_recommendations` without modifying Knowledge, Retrieval, Planner, MCP, or Recommendation modules.

| Capability | Description |
|---|---|
| **Scan snapshots** | Aggregate metrics per scan (resources, savings, domain breakdown) |
| **Delta engine** | Compare scans — additions, removals, regressions, improvements |
| **Trend engine** | Time-series analytics across captured snapshots |
| **Lifecycle tracking** | Recommendation states: new, accepted, implemented, resolved |
| **Executive summaries** | Board-ready change narratives |

---

## Architecture

```mermaid
flowchart TB
    subgraph Existing["Existing Data (unchanged)"]
        RH[(resource_history)]
        ER[(enterprise_recommendations)]
    end

    subgraph "Phase 8 — Continuous Intelligence"
        SNAP[Snapshot Builder]
        DELTA[Delta Engine]
        TREND[Trend Engine]
        LIFE[Lifecycle Tracker]
        EXEC[Executive Summary]
        STORE[(intelligence_scan_snapshots\nrecommendation_lifecycle_events)]
    end

    subgraph API["/api/agentic/intelligence/*"]
        CMP[compare]
        TRD[trends]
        MET[metrics/historical]
        LC[lifecycle]
    end

    RH --> SNAP
    ER --> SNAP
    SNAP --> STORE
    STORE --> TREND
    RH --> DELTA
    ER --> LIFE
    DELTA --> EXEC
    LIFE --> EXEC
    SNAP --> API
    DELTA --> CMP
    TREND --> TRD
    STORE --> MET
    LIFE --> LC
```

---

## Delta Engine Domains

| Domain | Signals |
|---|---|
| **FinOps** | Cost, savings, cost recommendations |
| **Security** | Security scores, security impact |
| **Compliance** | Compliance impact, policy resources |
| **DevOps** | Monitor/insights, operational excellence |
| **Governance** | Resource sprawl, provisioning state |

---

## Sequence — Scan Comparison

```mermaid
sequenceDiagram
    participant Client
    participant API as /intelligence/compare
    participant DELTA as Delta Engine
    participant LIFE as Lifecycle
    participant EXEC as Executive

    Client->>API: POST { baseline_scan_id, current_scan_id }
    API->>DELTA: compare_scans()
    DELTA-->>API: additions, removals, regressions
    API->>LIFE: detect_lifecycle_changes()
    LIFE-->>API: new / resolved / implemented
    API->>EXEC: generate_executive_change_summary()
    EXEC-->>Client: comparison + lifecycle + executive_summary
```

---

## Package Map

```
agentic/intelligence/
├── models.py       ScanSnapshot, ScanComparison, TrendAnalytics, LifecycleEvent
├── domains.py      FinOps / Security / Compliance / DevOps / Governance mapping
├── store.py        DDL + SQL for new intelligence tables
├── snapshot.py     Capture aggregate snapshot from resource_history
├── delta.py        Compare two scans
├── trends.py       Trend analytics over snapshots
├── lifecycle.py    Recommendation lifecycle detection
├── executive.py    Executive change summaries
├── pipeline.py     Orchestrator
└── metrics.py      Cumulative counters
```

---

## HTTP Endpoints

| Method | Path | Description |
|---|---|---|
| `POST` | `/intelligence/snapshots/capture` | Capture snapshot for scan_id |
| `GET` | `/intelligence/snapshots` | List stored snapshots |
| `POST` | `/intelligence/compare` | Full scan comparison |
| `GET` | `/intelligence/trends` | Trend analysis |
| `GET` | `/intelligence/metrics/historical` | Historical snapshot metrics |
| `GET` | `/intelligence/lifecycle` | Lifecycle events |
| `POST` | `/intelligence/lifecycle/update` | Manual status update |
| `POST` | `/intelligence/executive-summary` | Executive change summary |
| `GET` | `/intelligence/status` | Last run + metrics |
| `GET` | `/intelligence/health` | Health probe |

---

## Feature Flags

| Variable | Default | Purpose |
|---|---|---|
| `INTELLIGENCE_ENABLED` | `false` | Master switch |
| `INTELLIGENCE_TREND_MAX_SCANS` | `24` | Trend window size |
| `INTELLIGENCE_AUTO_CAPTURE_SNAPSHOT` | `false` | Future auto-capture hook |

---

## Rollback Strategy

1. Set `INTELLIGENCE_ENABLED=false` — all endpoints return 503.
2. New tables (`intelligence_scan_snapshots`, `recommendation_lifecycle_events`) are additive — drop only if fully rolling back Phase 8.
3. `resource_history` and knowledge pipeline unchanged.

---

## Production Readiness Checklist

- [ ] Run knowledge pipeline for each scan to populate `resource_history`
- [ ] Set `INTELLIGENCE_ENABLED=true`
- [ ] Capture snapshots after each scan: `POST /intelligence/snapshots/capture`
- [ ] Schedule periodic compare between latest and previous scan
- [ ] Monitor `/api/agentic/intelligence/health`
- [ ] Review lifecycle events for recommendation remediation tracking
- [ ] Run `pytest tests/test_agentic_phase8.py` in CI
- [ ] Verify existing `/knowledge/versions` endpoints still work unchanged

---

## Related Docs

- [Knowledge Layer](../agentic/knowledge/README.md)
- [Recommendation Engine](./RECOMMENDATION_ENGINE.md)
