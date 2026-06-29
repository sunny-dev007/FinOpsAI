"""
Enterprise Recommendation Engine orchestrator.
"""

from __future__ import annotations

import time
from typing import Any, Optional

from agentic.recommendations.enricher import from_enterprise_rec
from agentic.recommendations.executive import generate_executive_summary
from agentic.recommendations.metrics import record_run
from agentic.recommendations.models import (
    BusinessRecommendation,
    RecommendationRequest,
    RecommendationResult,
)
from agentic.recommendations.scoring import rank_recommendations
from agentic.recommendations.sources import from_hits, load_from_sql
from agentic.retrieval.models import RetrievalHit
from config.settings import get_settings
from utils.logger import get_logger

log = get_logger(__name__)

_LAST_STATUS: dict[str, Any] = {"status": "never_run"}


async def run_recommendation_engine(
    request: RecommendationRequest,
    *,
    hits: list[RetrievalHit] | None = None,
    domain_hint: str | None = None,
) -> RecommendationResult:
    """
    Generate business-ready recommendations from SQL store and/or retrieval hits.

    Does not modify upstream pipelines — consumes their output when provided.
    """
    started = time.monotonic()
    s = get_settings()
    limit = min(request.limit, int(getattr(s, "recommendations_max_per_run", 50)))
    min_conf = max(request.min_confidence, float(getattr(s, "recommendations_min_confidence", 0.0)))
    warnings: list[str] = []
    recs: list[BusinessRecommendation] = []
    seen: set[str] = set()

    try:
        sql_recs = await load_from_sql(
            scan_id=request.scan_id,
            category=request.category,
            priority=request.priority,
            limit=limit,
        )
        for r in sql_recs:
            if r.recommendation_id not in seen:
                seen.add(r.recommendation_id)
                recs.append(r)

        hit_list = hits or request.hits or []
        if hit_list:
            parsed = [h if isinstance(h, RetrievalHit) else RetrievalHit.from_dict(h) for h in hit_list]
            for r in from_hits(parsed, domain_hint=domain_hint):
                if r.recommendation_id not in seen:
                    seen.add(r.recommendation_id)
                    recs.append(r)

        if not recs:
            warnings.append("No recommendations found in SQL store or provided hits")

        recs = [r for r in recs if r.confidence >= min_conf]
        recs = rank_recommendations(recs)[:limit]

        summary = None
        if request.include_executive_summary and recs:
            summary = generate_executive_summary(recs, query=request.query)

        elapsed = round(time.monotonic() - started, 3)
        metrics = {
            "elapsed_seconds": elapsed,
            "count": len(recs),
            "from_sql": len(sql_recs) if sql_recs else 0,
            "from_hits": len(hit_list),
        }
        record_run(count=len(recs))
        _LAST_STATUS.update({
            "status": "complete",
            "count": len(recs),
            "elapsed_seconds": elapsed,
        })
        log.info("recommendations.engine.done", count=len(recs), elapsed=elapsed)
        return RecommendationResult(
            recommendations=recs,
            executive_summary=summary,
            metrics=metrics,
            warnings=warnings,
        )
    except Exception as exc:
        log.exception("recommendations.engine.failed")
        record_run(count=0, error=str(exc))
        _LAST_STATUS.update({"status": "error", "error": str(exc)})
        return RecommendationResult(
            warnings=warnings + [f"{type(exc).__name__}: {exc}"],
            metrics={"elapsed_seconds": round(time.monotonic() - started, 3)},
        )


async def enrich_hits_to_recommendations(
    hits: list[Any],
    *,
    query: str | None = None,
    scan_id: str | None = None,
    domain_hint: str | None = None,
) -> RecommendationResult:
    """Convenience wrapper for planner/retrieval integration."""
    req = RecommendationRequest(
        query=query,
        scan_id=scan_id,
        include_executive_summary=True,
    )
    parsed = [
        h if isinstance(h, RetrievalHit) else RetrievalHit.from_dict(h)
        for h in hits
    ]
    return await run_recommendation_engine(req, hits=parsed, domain_hint=domain_hint)


def last_status() -> dict[str, Any]:
    return dict(_LAST_STATUS)
