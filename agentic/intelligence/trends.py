"""
Trend Engine — analytics over historical scan snapshots.
"""

from __future__ import annotations

from agentic.intelligence.models import TrendAnalytics, TrendPoint
from agentic.intelligence.snapshot import snapshot_from_row
from agentic.intelligence.store import IntelligenceStore
from sqlalchemy.ext.asyncio import AsyncSession
from utils.logger import get_logger

log = get_logger(__name__)


async def analyze_trends(session: AsyncSession, *, limit: int = 12) -> TrendAnalytics:
    """Build trend series from stored scan snapshots."""
    await IntelligenceStore.ensure_tables(session)
    rows = await IntelligenceStore.list_snapshots(session, limit=limit)
    rows = list(reversed(rows))  # chronological

    points: list[TrendPoint] = []
    for row in rows:
        snap = snapshot_from_row(row)
        captured = row.get("captured_at")
        if hasattr(captured, "isoformat"):
            captured = captured.isoformat()
        domains = {
            d.domain: d.to_dict() for d in snap.domains
        }
        points.append(TrendPoint(
            scan_id=snap.scan_id,
            captured_at=str(captured or snap.captured_at),
            resource_count=snap.resource_count,
            recommendation_count=snap.recommendation_count,
            total_monthly_savings_inr=snap.total_monthly_savings_inr,
            total_monthly_cost_inr=snap.total_monthly_cost_inr,
            domains=domains,
        ))

    direction = _compute_direction(points)
    insights = _generate_insights(points, direction)

    log.info("intelligence.trends.analyzed", points=len(points))
    return TrendAnalytics(points=points, direction=direction, insights=insights)


def _compute_direction(points: list[TrendPoint]) -> dict[str, str]:
    if len(points) < 2:
        return {"overall": "insufficient_data"}
    first, last = points[0], points[-1]
    direction: dict[str, str] = {}
    rc = last.resource_count - first.resource_count
    direction["resources"] = "up" if rc > 0 else ("down" if rc < 0 else "flat")
    sc = last.total_monthly_savings_inr - first.total_monthly_savings_inr
    direction["savings_opportunity"] = "up" if sc > 0 else ("down" if sc < 0 else "flat")
    cc = last.total_monthly_cost_inr - first.total_monthly_cost_inr
    direction["cost"] = "up" if cc > 0 else ("down" if cc < 0 else "flat")
    rec = last.recommendation_count - first.recommendation_count
    direction["recommendations"] = "up" if rec > 0 else ("down" if rec < 0 else "flat")
    return direction


def _generate_insights(points: list[TrendPoint], direction: dict[str, str]) -> list[str]:
    if len(points) < 2:
        return ["Insufficient scan history for trend analysis — capture at least two snapshots."]
    insights: list[str] = []
    if direction.get("cost") == "up":
        insights.append("Estimated monthly cost trend is increasing across scans.")
    elif direction.get("cost") == "down":
        insights.append("Estimated monthly cost trend is decreasing — positive FinOps signal.")
    if direction.get("savings_opportunity") == "up":
        insights.append("Identified savings opportunities are growing — prioritize P0/P1 items.")
    if direction.get("resources") == "up":
        insights.append("Resource count is growing — review sprawl and tagging governance.")
    if direction.get("recommendations") == "down":
        insights.append("Open recommendation count is declining — remediation may be in progress.")
    if not insights:
        insights.append("Estate metrics are relatively stable across the observation window.")
    return insights
