"""
Continuous Intelligence Engine orchestrator.
"""

from __future__ import annotations

import time
from typing import Any

from agentic.intelligence.delta import compare_scans
from agentic.intelligence.executive import generate_executive_change_summary
from agentic.intelligence.lifecycle import detect_lifecycle_changes, lifecycle_summary
from agentic.intelligence.metrics import (
    record_comparison,
    record_error,
    record_lifecycle,
    record_snapshot,
    record_trends,
)
from agentic.intelligence.models import IntelligenceRequest
from agentic.intelligence.snapshot import capture_scan_snapshot
from agentic.intelligence.trends import analyze_trends
from db.connection import get_session
from utils.logger import get_logger

log = get_logger(__name__)

_LAST_STATUS: dict[str, Any] = {"status": "never_run"}


async def run_snapshot_capture(scan_id: str) -> dict[str, Any]:
    async with get_session() as session:
        snap = await capture_scan_snapshot(session, scan_id)
    record_snapshot()
    _LAST_STATUS.update({"status": "snapshot", "scan_id": scan_id})
    return snap.to_dict()


async def run_scan_comparison(
    baseline_scan_id: str,
    current_scan_id: str,
    *,
    include_lifecycle: bool = True,
    include_executive: bool = True,
) -> dict[str, Any]:
    started = time.monotonic()
    try:
        async with get_session() as session:
            comparison = await compare_scans(session, baseline_scan_id, current_scan_id)
            result: dict[str, Any] = {"comparison": comparison.to_dict()}

            if include_lifecycle:
                events = await detect_lifecycle_changes(session, baseline_scan_id, current_scan_id)
                record_lifecycle(len(events))
                lc_sum = await lifecycle_summary(session, current_scan_id)
                result["lifecycle"] = {
                    "events": [e.to_dict() for e in events],
                    "summary": lc_sum,
                }
            else:
                lc_sum = {}

            if include_executive:
                result["executive_summary"] = generate_executive_change_summary(
                    comparison,
                    lifecycle_summary=lc_sum if include_lifecycle else {},
                ).to_dict()

        record_comparison()
        _LAST_STATUS.update({
            "status": "comparison",
            "baseline": baseline_scan_id,
            "current": current_scan_id,
            "elapsed_seconds": round(time.monotonic() - started, 3),
        })
        return result
    except Exception as exc:
        record_error(str(exc))
        raise


async def run_trend_analysis(limit: int = 12) -> dict[str, Any]:
    async with get_session() as session:
        trends = await analyze_trends(session, limit=limit)
    record_trends()
    _LAST_STATUS.update({"status": "trends", "points": len(trends.points)})
    return trends.to_dict()


async def list_historical_metrics(limit: int = 50) -> dict[str, Any]:
    from agentic.intelligence.store import IntelligenceStore
    async with get_session() as session:
        await IntelligenceStore.ensure_tables(session)
        rows = await IntelligenceStore.list_snapshots(session, limit=limit)
    return {"count": len(rows), "snapshots": rows}


def last_status() -> dict[str, Any]:
    return dict(_LAST_STATUS)
