"""
Recommendation data sources — SQL store and retrieval hits.
"""

from __future__ import annotations

import json
from typing import Any, Optional

from agentic.knowledge.recommendations import EnterpriseRecommendation, RecommendationBuilder
from agentic.knowledge.store import KnowledgeStore
from agentic.recommendations.enricher import from_enterprise_rec, from_retrieval_hit
from agentic.recommendations.models import BusinessRecommendation
from agentic.retrieval.models import RetrievalHit
from db.connection import get_session
from utils.logger import get_logger

log = get_logger(__name__)


async def load_from_sql(
    *,
    scan_id: Optional[str] = None,
    category: Optional[str] = None,
    priority: Optional[str] = None,
    limit: int = 100,
) -> list[BusinessRecommendation]:
    """Load enterprise_recommendations from Azure SQL and enrich."""
    async with get_session() as session:
        rows = await KnowledgeStore.recommendations(
            session,
            scan_id=scan_id,
            category=category,
            priority=priority,
            limit=limit,
        )
    return [_row_to_business(r) for r in rows]


def from_hits(
    hits: list[RetrievalHit],
    *,
    domain_hint: str | None = None,
) -> list[BusinessRecommendation]:
    """Extract business recommendations from planner/retrieval hits."""
    out: list[BusinessRecommendation] = []
    seen: set[str] = set()
    for h in hits:
        br = from_retrieval_hit(h, domain_hint=domain_hint)
        if br and br.recommendation_id not in seen:
            seen.add(br.recommendation_id)
            out.append(br)
    return out


def _row_to_business(row: dict[str, Any]) -> BusinessRecommendation:
    impl = row.get("implementation_steps_json")
    rollback = row.get("rollback_steps_json")
    evidence = row.get("evidence_json")
    tags = row.get("tags_json")
    er = EnterpriseRecommendation(
        rec_id=row.get("rec_id") or "",
        source=row.get("source") or "sql",
        title=row.get("title") or "",
        problem=row.get("problem") or "",
        resource_id=row.get("resource_id"),
        resource_name=row.get("resource_name"),
        resource_type=row.get("resource_type"),
        business_impact=row.get("business_impact") or "low",
        technical_impact=row.get("technical_impact") or "low",
        cost_impact=row.get("cost_impact") or "low",
        security_impact=row.get("security_impact") or "low",
        compliance_impact=row.get("compliance_impact") or "low",
        implementation_steps=_parse_json_list(impl),
        rollback_steps=_parse_json_list(rollback),
        estimated_monthly_savings_inr=_float_or_none(row.get("estimated_monthly_savings_inr")),
        estimated_monthly_savings_usd=_float_or_none(row.get("estimated_monthly_savings_usd")),
        priority=row.get("priority") or "P3",
        category=row.get("category") or "general",
        confidence=float(row.get("confidence") or 0.5),
        effort=row.get("effort") or "Medium",
        timeline=row.get("timeline") or "This Quarter",
        evidence=_parse_json_list(evidence) if isinstance(evidence, str) else (evidence or []),
        scan_id=row.get("scan_id"),
        tags=_parse_json_list(tags) if isinstance(tags, str) else (tags or []),
    )
    return from_enterprise_rec(er)


def _parse_json_list(raw: Any) -> list:
    if raw is None:
        return []
    if isinstance(raw, list):
        return raw
    try:
        v = json.loads(raw)
        return v if isinstance(v, list) else [str(v)]
    except (json.JSONDecodeError, TypeError):
        return [str(raw)] if raw else []


def _float_or_none(v: Any) -> float | None:
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None
