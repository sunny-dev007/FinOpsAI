"""
FastAPI router for the agentic AI layer.

Phase 1 endpoints (foundation only — no behaviour change to existing system):
    GET  /api/agentic/health    — feature-flag readiness snapshot
    GET  /api/agentic/config    — sanitised view of agentic config (no secrets)

Future phases plug into the same router:
    Phase 2: POST /api/agentic/ingest                   — manual ingestion trigger
             GET  /api/agentic/ingest/status            — last ingestion summary
    Phase 3: POST /api/agentic/retrieve                 — hybrid retrieval
    Phase 4: GET  /api/agentic/mcp/tools                — list MCP adapter tools
             POST /api/agentic/mcp/invoke               — execute a tool
    Phase 5: POST /api/agentic/chat                     — planner-driven chat

Every handler validates feature-flag readiness via agentic.config and short-circuits
with a clean 503 + JSON payload if the subsystem is OFF or misconfigured.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from agentic.config import (
    full_status,
    is_agentic_enabled,
    qdrant_status,
    embeddings_status,
    retrieval_status,
    mcp_status,
    planner_status,
    recommendations_status,
    intelligence_status,
)
from utils.logger import get_logger

log = get_logger(__name__)

router = APIRouter(prefix="/api/agentic", tags=["agentic"])


# ── helpers ──────────────────────────────────────────────────────────────────

def _disabled_response(reason: str) -> JSONResponse:
    """Standard 503 payload — never raises so callers can branch on it cleanly."""
    return JSONResponse(
        status_code=503,
        content={
            "enabled": False,
            "ready": False,
            "reason": reason,
            "hint": "Set AGENTIC_ENABLED=true and configure the relevant subsystem in .env",
        },
    )


# ── Phase 1: health + config ─────────────────────────────────────────────────

@router.get("/health")
async def agentic_health():
    """
    Public agentic-layer health snapshot.

    Always returns 200 (no auth required) so dashboards / monitoring probes can
    sample it. The payload itself indicates readiness.
    """
    payload = full_status()
    log.debug("agentic.health.probed", **{k: v for k, v in payload.items() if k != "subsystems"})
    return payload


@router.get("/config")
async def agentic_config():
    """
    Sanitised configuration view — never includes API keys.
    Useful for the dashboard "Agentic AI" admin panel.
    """
    s = full_status()
    return {
        "agentic_enabled":        s["agentic_enabled"],
        "auto_ingest_after_scan": s["auto_ingest_after_scan"],
        "subsystems": {
            k: {
                "enabled":     v["enabled"],
                "configured":  v["configured"],
                "ready":       v["ready"],
                "reason":      v["reason"],
                "extras":      v.get("extras", {}),
            }
            for k, v in s["subsystems"].items()
        },
    }


# ── Phase 2: Ingestion ───────────────────────────────────────────────────────

@router.post("/ingest")
async def agentic_ingest(body: dict | None = None):
    """
    Run the ingestion pipeline (Markdown + JSON scan reports → Qdrant).

    Optional JSON body:
        {
          "scan_id":      "<override timestamp>",
          "tenant_id":    "<azure-tenant-uuid>",
          "sources":      ["markdown","json","ai_analysis"],
          "replace_scan": true
        }
    """
    if not is_agentic_enabled():
        return _disabled_response("AGENTIC_ENABLED=false")
    q = qdrant_status()
    if not q.configured:
        return _disabled_response(q.reason or "Qdrant not configured")
    e = embeddings_status()
    if not e.configured:
        return _disabled_response(e.reason or "Embeddings not configured")

    body = body or {}
    from agentic.ingestion.pipeline import run_ingestion
    result = await run_ingestion(
        scan_id=body.get("scan_id"),
        tenant_id=body.get("tenant_id"),
        sources=body.get("sources"),
        replace_scan=bool(body.get("replace_scan", True)),
    )
    if result.error:
        log.warning("agentic.ingest.error", error=result.error, scan_id=result.scan_id)
        return JSONResponse(status_code=500, content=result.to_dict())
    return result.to_dict()


@router.get("/ingest/status")
async def agentic_ingest_status():
    """Snapshot of the most recent ingestion run + Qdrant collection state."""
    if not is_agentic_enabled():
        return _disabled_response("AGENTIC_ENABLED=false")
    from agentic.ingestion.pipeline import last_status
    payload = {
        "last_run":   last_status(),
        "qdrant":     qdrant_status().to_dict(),
        "embeddings": embeddings_status().to_dict(),
    }
    q = qdrant_status()
    if q.configured:
        try:
            from agentic.ingestion.qdrant_store import collection_info
            payload["collection"] = collection_info()
        except Exception as exc:
            payload["collection_error"] = str(exc)[:200]
    return payload


# ── Phase 3: Enterprise Knowledge Layer ──────────────────────────────────────

@router.get("/knowledge/categories")
async def knowledge_categories():
    """List the 9 enterprise document categories with metadata."""
    if not is_agentic_enabled():
        return _disabled_response("AGENTIC_ENABLED=false")
    from agentic.knowledge.categories import CATEGORIES
    return {
        "categories": [
            {
                "slug":        c.slug,
                "title":       c.title,
                "description": c.description,
                "priority":    c.priority,
                "advisor_match": list(c.advisor_match),
                "signal_match":  list(c.signal_match),
            }
            for c in CATEGORIES
        ]
    }


@router.post("/knowledge/build")
async def knowledge_build(body: dict | None = None):
    """
    Build (or rebuild) the knowledge layer for a given scan_id.

    Body:
        { "scan_id": "<optional>", "subscription_ids": ["..."] }
    """
    if not is_agentic_enabled():
        return _disabled_response("AGENTIC_ENABLED=false")
    body = body or {}
    from agentic.knowledge.pipeline import run_knowledge_pipeline
    res = await run_knowledge_pipeline(
        scan_id=body.get("scan_id"),
        subscription_ids=body.get("subscription_ids"),
    )
    if res.error:
        return JSONResponse(status_code=500, content=res.to_dict())
    return res.to_dict()


@router.get("/knowledge/status")
async def knowledge_status():
    """Snapshot of the most recent knowledge-layer run."""
    if not is_agentic_enabled():
        return _disabled_response("AGENTIC_ENABLED=false")
    from agentic.knowledge.pipeline import last_status
    return {"last_run": last_status()}


@router.get("/knowledge/relationships")
async def knowledge_relationships(
    source_id: str | None = None,
    target_id: str | None = None,
    rel_type: str | None = None,
    scan_id: str | None = None,
    limit: int = 200,
):
    """Query the resource relationship graph."""
    if not is_agentic_enabled():
        return _disabled_response("AGENTIC_ENABLED=false")
    from db.connection import get_session
    from agentic.knowledge.store import KnowledgeStore
    async with get_session() as session:
        rows = await KnowledgeStore.relationships_for(
            session,
            source_id=source_id, target_id=target_id,
            rel_type=rel_type, scan_id=scan_id, limit=limit,
        )
    return {"count": len(rows), "edges": [_normalise_edge(r) for r in rows]}


@router.get("/knowledge/recommendations")
async def knowledge_recommendations(
    scan_id: str | None = None,
    priority: str | None = None,
    category: str | None = None,
    source: str | None = None,
    limit: int = 100,
):
    """List structured enterprise recommendations."""
    if not is_agentic_enabled():
        return _disabled_response("AGENTIC_ENABLED=false")
    from db.connection import get_session
    from agentic.knowledge.store import KnowledgeStore
    async with get_session() as session:
        rows = await KnowledgeStore.recommendations(
            session, scan_id=scan_id, priority=priority,
            category=category, source=source, limit=limit,
        )
    return {"count": len(rows), "recommendations": rows}


@router.get("/knowledge/versions")
async def knowledge_versions(limit: int = 50):
    """List every scan_id that has resource history."""
    if not is_agentic_enabled():
        return _disabled_response("AGENTIC_ENABLED=false")
    from db.connection import get_session
    from agentic.knowledge.versions import VersionStore
    async with get_session() as session:
        scans = await VersionStore.list_scan_ids(session, limit=limit)
    return {"count": len(scans), "scans": scans}


@router.get("/knowledge/versions/{resource_id:path}")
async def knowledge_versions_resource(resource_id: str, limit: int = 20):
    """Trend view for one resource across scans."""
    if not is_agentic_enabled():
        return _disabled_response("AGENTIC_ENABLED=false")
    from db.connection import get_session
    from agentic.knowledge.versions import VersionStore
    async with get_session() as session:
        trend = await VersionStore.history(session, resource_id, limit=limit)
    return trend.to_dict()


def _normalise_edge(row: dict) -> dict:
    import json as _json
    out = dict(row)
    props = out.get("properties")
    if isinstance(props, str):
        try:
            out["properties"] = _json.loads(props)
        except Exception:
            out["properties"] = {}
    return out


# ── Phase 4: Enterprise Hybrid Retrieval Engine ──────────────────────────────

@router.post("/retrieve")
async def agentic_retrieve(body: dict | None = None):
    """
    Hybrid retrieval: vector + keyword + SQL + graph → RRF → rerank → compress.

    Body:
        {
          "query": "required user question",
          "scan_id": "optional",
          "subscription_ids": ["..."],
          "enterprise_category": "cost_optimization",
          "top_k": 20,
          "rerank": true,
          "compress": true,
          "generate_answer": false
        }
    """
    if not is_agentic_enabled():
        return _disabled_response("AGENTIC_ENABLED=false")
    r = retrieval_status()
    if not r.enabled:
        return _disabled_response(r.reason or "RETRIEVAL_ENABLED=false")
    if not r.configured:
        return _disabled_response(r.reason or "Retrieval not configured")

    try:
        from agentic.retrieval.models import RetrievalRequest
        from agentic.retrieval.pipeline import run_retrieval
        req = RetrievalRequest.from_body(body)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    result = await run_retrieval(req)
    if result.error and not result.hits:
        log.warning("agentic.retrieve.error", error=result.error, query=req.query[:80])
        return JSONResponse(status_code=500, content=result.to_dict())
    return result.to_dict()


@router.get("/retrieve/status")
async def agentic_retrieve_status():
    """Snapshot of the most recent retrieval run + cumulative metrics."""
    if not is_agentic_enabled():
        return _disabled_response("AGENTIC_ENABLED=false")
    from agentic.retrieval.metrics import global_metrics
    from agentic.retrieval.pipeline import last_status
    return {
        "last_run": last_status(),
        "retrieval": retrieval_status().to_dict(),
        "cumulative_metrics": global_metrics(),
    }


@router.get("/retrieve/health")
async def agentic_retrieve_health():
    """Retrieval subsystem health (always 200; payload indicates readiness)."""
    from agentic.retrieval.metrics import global_metrics
    return {
        "retrieval": retrieval_status().to_dict(),
        "cumulative_metrics": global_metrics(),
    }


# ── Phase 6: MCP Gateway ─────────────────────────────────────────────────────

@router.get("/mcp/tools")
async def agentic_mcp_tools():
    if not is_agentic_enabled():
        return _disabled_response("AGENTIC_ENABLED=false")
    from agentic.mcp.gateway import get_gateway
    gw = get_gateway()
    tools = [t.to_dict() for t in gw.list_tools()]
    return {
        "gateway": mcp_status().to_dict(),
        "tool_count": len(tools),
        "tools": tools,
    }


@router.post("/mcp/invoke")
async def agentic_mcp_invoke(body: dict | None = None):
    if not is_agentic_enabled():
        return _disabled_response("AGENTIC_ENABLED=false")
    from agentic.mcp.gateway import get_gateway
    from agentic.mcp.models import ToolInvokeRequest
    try:
        req = ToolInvokeRequest.from_body(body)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    result = await get_gateway().invoke(req.tool, req.arguments)
    status = 200 if result.success else 502
    return JSONResponse(status_code=status, content=result.to_dict())


@router.get("/mcp/status")
async def agentic_mcp_status():
    if not is_agentic_enabled():
        return _disabled_response("AGENTIC_ENABLED=false")
    from agentic.mcp.gateway import get_gateway
    from agentic.mcp.registry import get_registry
    gw = get_gateway()
    return {
        "mcp_gateway": mcp_status().to_dict(),
        "adapters_registered": get_registry().adapter_names(),
        "enabled_adapters": sorted(gw.enabled_adapters()),
    }


@router.get("/mcp/health")
async def agentic_mcp_health():
    """MCP health probe — always 200; payload indicates readiness."""
    from agentic.mcp.metrics import global_metrics
    from agentic.mcp.gateway import get_gateway
    gw = get_gateway()
    st = mcp_status()
    return {
        "mcp_gateway": st.to_dict(),
        "tools_available": len(gw.list_tools()),
        "cumulative_metrics": global_metrics(),
    }


# ── Phase 5: Planner Agent ───────────────────────────────────────────────────

@router.post("/planner/run")
async def planner_run(body: dict | None = None):
    """
    Run the Planner Agent (classify → plan → parallel retrieval → merge → answer).

    Body: same as ``/api/agentic/chat`` — ``query`` or ``message`` required.
    Set ``plan_only: true`` to return execution plan without retrieval.
    Set ``debug: true`` to include task diagnostics.
    """
    if not is_agentic_enabled():
        return _disabled_response("AGENTIC_ENABLED=false")
    p = planner_status()
    if not p.enabled:
        return _disabled_response(p.reason or "PLANNER_ENABLED=false")
    if not p.configured:
        return _disabled_response(p.reason or "Planner not configured")

    try:
        from agentic.planner.models import PlannerRequest
        from agentic.planner.pipeline import run_planner
        req = PlannerRequest.from_body(body)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    result = await run_planner(req)
    if result.error and not result.hits:
        return JSONResponse(status_code=500, content=result.to_dict())
    return result.to_dict()


@router.post("/planner/plan")
async def planner_plan(body: dict | None = None):
    """Dry-run: return execution plan + classification without running retrieval."""
    if not is_agentic_enabled():
        return _disabled_response("AGENTIC_ENABLED=false")
    p = planner_status()
    if not p.enabled:
        return _disabled_response(p.reason or "PLANNER_ENABLED=false")

    try:
        from agentic.planner.models import PlannerRequest
        from agentic.planner.pipeline import build_execution_plan
        from agentic.planner.classifier import classify_request
        req = PlannerRequest.from_body(body)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    classification = classify_request(req.query, domain_override=req.domain)
    plan = build_execution_plan(req, classification)
    return {
        "query": req.query,
        "classification": classification.to_dict(),
        "plan": plan.to_dict(),
    }


@router.get("/planner/domains")
async def planner_domains():
    """List supported request domains (FinOps, Security, …)."""
    if not is_agentic_enabled():
        return _disabled_response("AGENTIC_ENABLED=false")
    from agentic.planner.classifier import all_domains
    domains = all_domains()
    return {"count": len(domains), "domains": domains}


@router.get("/planner/status")
async def planner_status_endpoint():
    """Last planner run + cumulative metrics."""
    if not is_agentic_enabled():
        return _disabled_response("AGENTIC_ENABLED=false")
    from agentic.planner.metrics import global_metrics
    from agentic.planner.pipeline import last_status
    return {
        "last_run": last_status(),
        "planner": planner_status().to_dict(),
        "cumulative_metrics": global_metrics(),
    }


@router.get("/planner/health")
async def planner_health():
    """Planner subsystem health (always 200)."""
    from agentic.planner.metrics import global_metrics
    return {
        "planner": planner_status().to_dict(),
        "retrieval": retrieval_status().to_dict(),
        "cumulative_metrics": global_metrics(),
    }


@router.get("/planner/diagnostics")
async def planner_diagnostics():
    """Expose last run task-level diagnostics for debugging."""
    if not is_agentic_enabled():
        return _disabled_response("AGENTIC_ENABLED=false")
    from agentic.planner.pipeline import last_status
    last = last_status()
    return {
        "last_run": last,
        "planner": planner_status().to_dict(),
    }


# ── Phase 7: Enterprise Recommendation Engine ────────────────────────────────

@router.post("/recommendations/generate")
async def recommendations_generate(body: dict | None = None):
    """Generate business-ready recommendations from SQL store and optional hits."""
    if not is_agentic_enabled():
        return _disabled_response("AGENTIC_ENABLED=false")
    r = recommendations_status()
    if not r.enabled:
        return _disabled_response(r.reason or "RECOMMENDATIONS_ENABLED=false")

    try:
        from agentic.recommendations.models import RecommendationRequest
        from agentic.recommendations.pipeline import run_recommendation_engine
        req = RecommendationRequest.from_body(body)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    result = await run_recommendation_engine(req)
    return result.to_dict()


@router.get("/recommendations")
async def recommendations_list(
    scan_id: str | None = None,
    category: str | None = None,
    priority: str | None = None,
    limit: int = 50,
):
    """List enriched recommendations from the enterprise_recommendations table."""
    if not is_agentic_enabled():
        return _disabled_response("AGENTIC_ENABLED=false")
    r = recommendations_status()
    if not r.enabled:
        return _disabled_response(r.reason or "RECOMMENDATIONS_ENABLED=false")

    from agentic.recommendations.sources import load_from_sql
    from agentic.recommendations.scoring import rank_recommendations

    recs = await load_from_sql(
        scan_id=scan_id, category=category, priority=priority, limit=min(limit, 100),
    )
    recs = rank_recommendations(recs)
    return {"count": len(recs), "recommendations": [x.to_dict() for x in recs]}


@router.get("/recommendations/categories")
async def recommendations_categories():
    if not is_agentic_enabled():
        return _disabled_response("AGENTIC_ENABLED=false")
    from agentic.recommendations.categories import all_categories
    return {"categories": all_categories()}


@router.get("/recommendations/executive-summary")
async def recommendations_executive_summary(
    scan_id: str | None = None,
    limit: int = 50,
):
    if not is_agentic_enabled():
        return _disabled_response("AGENTIC_ENABLED=false")
    r = recommendations_status()
    if not r.enabled:
        return _disabled_response(r.reason or "RECOMMENDATIONS_ENABLED=false")

    from agentic.recommendations.sources import load_from_sql
    from agentic.recommendations.scoring import rank_recommendations
    from agentic.recommendations.executive import generate_executive_summary

    recs = rank_recommendations(await load_from_sql(scan_id=scan_id, limit=min(limit, 100)))
    summary = generate_executive_summary(recs)
    return summary.to_dict()


@router.get("/recommendations/status")
async def recommendations_status_endpoint():
    if not is_agentic_enabled():
        return _disabled_response("AGENTIC_ENABLED=false")
    from agentic.recommendations.metrics import global_metrics
    from agentic.recommendations.pipeline import last_status
    return {
        "last_run": last_status(),
        "recommendations": recommendations_status().to_dict(),
        "cumulative_metrics": global_metrics(),
    }


@router.get("/recommendations/health")
async def recommendations_health():
    from agentic.recommendations.metrics import global_metrics
    return {
        "recommendations": recommendations_status().to_dict(),
        "cumulative_metrics": global_metrics(),
    }


# ── Phase 8: Continuous Intelligence Engine ────────────────────────────────────

def _intelligence_disabled():
    if not is_agentic_enabled():
        return _disabled_response("AGENTIC_ENABLED=false")
    st = intelligence_status()
    if not st.enabled:
        return _disabled_response(st.reason or "INTELLIGENCE_ENABLED=false")
    return None


@router.post("/intelligence/snapshots/capture")
async def intelligence_capture_snapshot(body: dict | None = None):
    """Capture aggregate snapshot for a scan_id from resource_history."""
    blocked = _intelligence_disabled()
    if blocked:
        return blocked
    scan_id = (body or {}).get("scan_id")
    if not scan_id:
        raise HTTPException(status_code=422, detail="scan_id is required")
    from agentic.intelligence.pipeline import run_snapshot_capture
    return await run_snapshot_capture(scan_id)


@router.get("/intelligence/snapshots")
async def intelligence_list_snapshots(limit: int = 50):
    blocked = _intelligence_disabled()
    if blocked:
        return blocked
    from agentic.intelligence.pipeline import list_historical_metrics
    return await list_historical_metrics(limit=min(limit, 100))


@router.post("/intelligence/compare")
async def intelligence_compare(body: dict | None = None):
    """Compare two scans — additions, removals, regressions, improvements."""
    blocked = _intelligence_disabled()
    if blocked:
        return blocked
    body = body or {}
    baseline = body.get("baseline_scan_id")
    current = body.get("current_scan_id")
    if not baseline or not current:
        raise HTTPException(status_code=422, detail="baseline_scan_id and current_scan_id required")
    from agentic.intelligence.pipeline import run_scan_comparison
    return await run_scan_comparison(
        baseline, current,
        include_lifecycle=bool(body.get("include_lifecycle", True)),
        include_executive=bool(body.get("include_executive_summary", True)),
    )


@router.get("/intelligence/trends")
async def intelligence_trends(limit: int = 12):
    blocked = _intelligence_disabled()
    if blocked:
        return blocked
    from config.settings import get_settings
    from agentic.intelligence.pipeline import run_trend_analysis
    max_scans = int(get_settings().intelligence_trend_max_scans)
    return await run_trend_analysis(limit=min(limit, max_scans))


@router.get("/intelligence/metrics/historical")
async def intelligence_historical_metrics(limit: int = 50):
    blocked = _intelligence_disabled()
    if blocked:
        return blocked
    from agentic.intelligence.pipeline import list_historical_metrics
    return await list_historical_metrics(limit=min(limit, 100))


@router.get("/intelligence/lifecycle")
async def intelligence_lifecycle(scan_id: str | None = None, status: str | None = None, limit: int = 200):
    blocked = _intelligence_disabled()
    if blocked:
        return blocked
    from db.connection import get_session
    from agentic.intelligence.store import IntelligenceStore
    async with get_session() as session:
        await IntelligenceStore.ensure_tables(session)
        events = await IntelligenceStore.lifecycle_for_scan(
            session, scan_id=scan_id, status=status, limit=min(limit, 500),
        )
    return {"count": len(events), "events": events}


@router.post("/intelligence/lifecycle/update")
async def intelligence_lifecycle_update(body: dict | None = None):
    """Manually mark a recommendation lifecycle status (e.g. accepted)."""
    blocked = _intelligence_disabled()
    if blocked:
        return blocked
    body = body or {}
    rec_id = body.get("rec_id")
    scan_id = body.get("scan_id")
    status = body.get("status")
    if not rec_id or not scan_id or not status:
        raise HTTPException(status_code=422, detail="rec_id, scan_id, and status required")
    from db.connection import get_session
    from agentic.intelligence.lifecycle import update_lifecycle_status
    async with get_session() as session:
        ev = await update_lifecycle_status(
            session, rec_id=rec_id, scan_id=scan_id, status=status,
            title=body.get("title") or "",
        )
    return ev.to_dict()


@router.post("/intelligence/executive-summary")
async def intelligence_executive_summary(body: dict | None = None):
    blocked = _intelligence_disabled()
    if blocked:
        return blocked
    body = body or {}
    baseline = body.get("baseline_scan_id")
    current = body.get("current_scan_id")
    if not baseline or not current:
        raise HTTPException(status_code=422, detail="baseline_scan_id and current_scan_id required")
    from agentic.intelligence.pipeline import run_scan_comparison
    result = await run_scan_comparison(baseline, current, include_executive=True)
    return result.get("executive_summary") or {}


@router.get("/intelligence/status")
async def intelligence_status_endpoint():
    if not is_agentic_enabled():
        return _disabled_response("AGENTIC_ENABLED=false")
    from agentic.intelligence.metrics import global_metrics
    from agentic.intelligence.pipeline import last_status
    return {
        "last_run": last_status(),
        "intelligence": intelligence_status().to_dict(),
        "cumulative_metrics": global_metrics(),
    }


@router.get("/intelligence/health")
async def intelligence_health():
    from agentic.intelligence.metrics import global_metrics
    return {
        "intelligence": intelligence_status().to_dict(),
        "cumulative_metrics": global_metrics(),
    }


@router.post("/chat")
async def agentic_chat(body: dict | None = None):
    """
    Planner-driven chat — alias for ``POST /api/agentic/planner/run``.

    Accepts ``message`` or ``query`` in the JSON body.
    """
    if not is_agentic_enabled():
        return _disabled_response("AGENTIC_ENABLED=false")
    p = planner_status()
    if not p.enabled:
        return _disabled_response(p.reason)
    if not p.configured:
        return _disabled_response(p.reason or "Planner not configured")

    try:
        from agentic.planner.models import PlannerRequest
        from agentic.planner.pipeline import run_planner
        req = PlannerRequest.from_body(body)
        if body and body.get("generate_answer") is None:
            req.generate_answer = True
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    result = await run_planner(req)
    if result.error and not result.hits:
        return JSONResponse(status_code=500, content=result.to_dict())
    return result.to_dict()
