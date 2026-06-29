"""
Scan snapshot builder — aggregates resource_history + recommendations per scan.
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from agentic.intelligence.domains import all_domains, classify_domain
from agentic.intelligence.models import DomainMetrics, ScanSnapshot
from agentic.intelligence.store import IntelligenceStore
from db.schema import qualify
from utils.logger import get_logger

log = get_logger(__name__)


async def capture_scan_snapshot(session: AsyncSession, scan_id: str) -> ScanSnapshot:
    """Build and persist an aggregate snapshot for scan_id."""
    await IntelligenceStore.ensure_tables(session)

    resources = await _load_resources(session, scan_id)
    recs = await _load_recommendations(session, scan_id)

    domain_map: dict[str, DomainMetrics] = {
        d: DomainMetrics(domain=d) for d in all_domains()
    }
    total_cost = 0.0
    total_savings = 0.0
    security_scores: list[float] = []
    risk_scores: list[float] = []

    for r in resources:
        snap = _parse_json(r.get("snapshot_json")) or {}
        biz = _parse_json(r.get("business_md_json")) or {}
        cls = _parse_json(r.get("classification_json")) or {}
        dom = classify_domain(
            category=cls.get("primary_category") or biz.get("business_domain"),
            resource_type=r.get("resource_type"),
        )
        dm = domain_map[dom]
        dm.resource_count += 1
        cost = float(biz.get("estimated_monthly_inr") or snap.get("monthly_cost_inr") or 0)
        total_cost += cost
        if biz.get("security_score") is not None:
            security_scores.append(float(biz["security_score"]))
        if biz.get("risk_score") is not None:
            risk_scores.append(float(biz["risk_score"]))

    for rec in recs:
        dom = classify_domain(
            category=rec.get("category"),
            security_impact=rec.get("security_impact"),
            cost_impact=rec.get("cost_impact"),
        )
        dm = domain_map[dom]
        dm.recommendation_count += 1
        savings = float(rec.get("estimated_monthly_savings_inr") or 0)
        total_savings += savings
        dm.estimated_monthly_savings_inr += savings
        if (rec.get("priority") or "") in ("P0", "P1"):
            dm.high_priority_count += 1

    for dom in domain_map.values():
        if security_scores:
            dom.security_score_avg = round(sum(security_scores) / len(security_scores), 2)
        if risk_scores:
            dom.risk_score_avg = round(sum(risk_scores) / len(risk_scores), 2)

    captured = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    snapshot = ScanSnapshot(
        scan_id=scan_id,
        captured_at=captured,
        resource_count=len(resources),
        recommendation_count=len(recs),
        total_monthly_savings_inr=round(total_savings, 2),
        total_monthly_cost_inr=round(total_cost, 2),
        domains=list(domain_map.values()),
        metadata={
            "source": "resource_history",
            "has_history": len(resources) > 0,
        },
    )

    await IntelligenceStore.upsert_snapshot(session, snapshot.to_dict())
    log.info("intelligence.snapshot.captured", scan_id=scan_id, resources=len(resources))
    return snapshot


async def _load_resources(session: AsyncSession, scan_id: str) -> list[dict]:
    hist = qualify("resource_history")
    rows = await session.execute(
        text(f"""
            SELECT resource_id, resource_type, name, snapshot_json,
                   business_md_json, classification_json
            FROM {hist}
            WHERE scan_id = :sid
        """),
        {"sid": scan_id},
    )
    return [dict(r) for r in rows.mappings().all()]


async def _load_recommendations(session: AsyncSession, scan_id: str) -> list[dict]:
    rec = qualify("enterprise_recommendations")
    rows = await session.execute(
        text(f"""
            SELECT rec_id, category, priority, cost_impact, security_impact,
                   compliance_impact, estimated_monthly_savings_inr, title
            FROM {rec}
            WHERE scan_id = :sid
        """),
        {"sid": scan_id},
    )
    return [dict(r) for r in rows.mappings().all()]


def snapshot_from_row(row: dict) -> ScanSnapshot:
    domains = [
        DomainMetrics(**d) if isinstance(d, dict) else d
        for d in (row.get("domains") or [])
    ]
    captured = row.get("captured_at")
    if hasattr(captured, "isoformat"):
        captured = captured.isoformat()
    return ScanSnapshot(
        scan_id=row["scan_id"],
        captured_at=str(captured or ""),
        resource_count=int(row.get("resource_count") or 0),
        recommendation_count=int(row.get("recommendation_count") or 0),
        total_monthly_savings_inr=float(row.get("total_monthly_savings_inr") or 0),
        total_monthly_cost_inr=float(row.get("total_monthly_cost_inr") or 0),
        domains=domains,
        metadata=row.get("metadata") or {},
    )


def _parse_json(raw: Any) -> dict | None:
    if raw is None:
        return None
    if isinstance(raw, dict):
        return raw
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
