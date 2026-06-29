# Planner Agent — Phase 5

> **Status:** Production-ready, feature-flagged, backward-compatible with Phases 1–4.  
> **Default state:** OFF (`PLANNER_ENABLED=false`). MCP is **not** implemented.

The Planner Agent sits **between user requests and the Hybrid Retrieval Engine**. It classifies intent, builds an execution plan, runs parallel retrieval tasks, merges evidence, validates quality, and produces structured context for the Enterprise Prompt Builder.

---

## 1. Architecture

```mermaid
flowchart TB
    subgraph User
        Q[User Question]
    end

    subgraph "Phase 5 — Planner Agent"
        C[Intent Classifier]
        CAP[Capability Selector]
        EP[Execution Planner]
        TG[Task Graph]
        COORD[Parallel Coordinator]
        MERGE[Merge + Dedupe]
        RRF[RRF via Retrieval]
        RR[Rerank]
        VAL[Evidence Validation]
        PB[Prompt Builder]
        LLM[Optional LLM Answer]
    end

    subgraph "Phase 4 — Retrieval Legs"
        V[Vector]
        K[Keyword]
        S[SQL]
        G[Graph]
    end

    Q --> C --> CAP --> EP --> TG --> COORD
    COORD --> V
    COORD --> K
    COORD --> S
    COORD --> G
    V --> MERGE
    K --> MERGE
    S --> MERGE
    G --> MERGE
    MERGE --> RRF --> RR --> VAL --> PB --> LLM
    PB --> OUT[Structured Response]
    LLM --> OUT
```

---

## 2. Sequence diagram — `POST /api/agentic/planner/run`

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant API as /api/agentic/planner/run
    participant PL as planner/pipeline
    participant CL as classifier
    participant EP as execution_plan
    participant CO as coordinator
    participant RL as retrieval legs
    participant PB as prompt_builder

    User->>API: POST { query, domain?, debug? }
    API->>PL: run_planner(request)
    PL->>CL: classify_request()
    PL->>EP: build_execution_plan()
    PL->>CO: execute_plan(task_graph)
    par parallel retrieval tasks
        CO->>RL: vector_search
        CO->>RL: keyword_search
        CO->>RL: sql_search
        CO->>RL: graph_search
    end
    CO->>PL: merge + RRF + rerank
    PL->>PL: validate_evidence + confidence
    PL->>PB: build_prompt + citations
    opt generate_answer
        PL->>PL: LLM answer
    end
    PL-->>API: PlannerResult
    API-->>User: 200 JSON
```

---

## 3. Request domains

| Domain | Category slug | Typical questions |
|---|---|---|
| **finops** | `cost_optimization` | Cost drivers, idle resources, savings |
| **security** | `security` | NSG, exposure, secrets |
| **compliance** | `compliance` | ISO, SOC, audit gaps |
| **devops** | `devops` | CI/CD, deployments, pipelines |
| **architecture** | `architecture` | Design, dependencies |
| **business** | `business` | Ownership, criticality |
| **executive** | `executive_summary` | Board summary, roadmap |

---

## 4. API endpoints

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/agentic/planner/run` | Full planner pipeline |
| `POST` | `/api/agentic/planner/plan` | Dry-run execution plan only |
| `GET` | `/api/agentic/planner/domains` | Supported domain catalog |
| `GET` | `/api/agentic/planner/status` | Last run + metrics |
| `GET` | `/api/agentic/planner/health` | Readiness probe |
| `GET` | `/api/agentic/planner/diagnostics` | Debug last run |
| `POST` | `/api/agentic/chat` | Alias for planner/run (`generate_answer` default true) |

**Unchanged:** `POST /api/agentic/retrieve` continues to work independently.

---

## 5. Feature flags

| Flag | Default |
|---|---|
| `PLANNER_ENABLED` | `false` |
| `PLANNER_MAX_PARALLEL_TASKS` | `8` |
| `PLANNER_SUBQUERY_ENABLED` | `true` |
| `PLANNER_MAX_SUBQUERIES` | `2` |
| `RETRIEVAL_ENABLED` | required `true` |
| `RETRIEVAL_GENERATE_ANSWER_ENABLED` | for LLM answers |

---

## 6. Example

```bash
curl -s -X POST http://localhost:8080/api/agentic/planner/plan \
  -H "Content-Type: application/json" \
  -d '{"query":"What P0 security and cost actions should we take this week?","debug":true}' | jq

curl -s -X POST http://localhost:8080/api/agentic/planner/run \
  -d '{"query":"Top 5 cost drivers","domain":"finops","generate_answer":false}' | jq '.confidence, .plan.plan_id'
```

---

## 7. Backward compatibility

- Phases 1–4 unchanged; `/retrieve` is not replaced.
- Planner defaults OFF.
- No MCP tools invoked.
- No SQL schema changes.

---

## 8. Verification

```bash
.venv/bin/python -m pytest tests/test_agentic_phase5.py -v
curl -s http://localhost:8080/api/agentic/planner/health | jq
```
