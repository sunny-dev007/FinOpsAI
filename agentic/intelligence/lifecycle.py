"""
Recommendation lifecycle tracker — new, accepted, implemented, resolved.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from agentic.intelligence.models import LifecycleEvent, LifecycleStatus
from agentic.intelligence.store import IntelligenceStore
from db.schema import qualify
from utils.logger import get_logger

log = get_logger(__name__)

_PRIORITY_RANK = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}


async def detect_lifecycle_changes(
    session: AsyncSession,
    baseline_scan_id: str,
    current_scan_id: str,
) -> list[LifecycleEvent]:
    """
    Compare recommendation sets between scans and emit lifecycle events.

    Rules:
      - rec in current not in baseline → new
      - rec in baseline not in current → resolved
      - same rec_id, priority improved (P2→P1) → implemented
      - same rec_id, priority worsened → regressed
    """
    await IntelligenceStore.ensure_tables(session)
    base = await _rec_map(session, baseline_scan_id)
    curr = await _rec_map(session, current_scan_id)
    events: list[LifecycleEvent] = []
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    for rec_id, rec in curr.items():
        if rec_id not in base:
            ev = LifecycleEvent(
                rec_id=rec_id,
                scan_id=current_scan_id,
                status="new",
                title=rec.get("title") or "",
                detected_at=now,
                metadata={"priority": rec.get("priority"), "category": rec.get("category")},
            )
            events.append(ev)
            await _persist_event(session, ev)

    for rec_id, rec in base.items():
        if rec_id not in curr:
            ev = LifecycleEvent(
                rec_id=rec_id,
                scan_id=current_scan_id,
                status="resolved",
                previous_status="new",
                title=rec.get("title") or "",
                detected_at=now,
                metadata={"baseline_scan": baseline_scan_id},
            )
            events.append(ev)
            await _persist_event(session, ev)

    for rec_id in set(base.keys()) & set(curr.keys()):
        bp = base[rec_id].get("priority") or "P3"
        cp = curr[rec_id].get("priority") or "P3"
        br = _PRIORITY_RANK.get(bp, 9)
        cr = _PRIORITY_RANK.get(cp, 9)
        if cr < br:
            ev = LifecycleEvent(
                rec_id=rec_id,
                scan_id=current_scan_id,
                status="implemented",
                previous_status="accepted",
                title=curr[rec_id].get("title") or "",
                detected_at=now,
                metadata={"priority_from": bp, "priority_to": cp},
            )
            events.append(ev)
            await _persist_event(session, ev)
        elif cr > br:
            ev = LifecycleEvent(
                rec_id=rec_id,
                scan_id=current_scan_id,
                status="regressed",
                previous_status="accepted",
                title=curr[rec_id].get("title") or "",
                detected_at=now,
                metadata={"priority_from": bp, "priority_to": cp},
            )
            events.append(ev)
            await _persist_event(session, ev)

    await session.commit()
    log.info("intelligence.lifecycle.detected", events=len(events))
    return events


async def update_lifecycle_status(
    session: AsyncSession,
    *,
    rec_id: str,
    scan_id: str,
    status: LifecycleStatus,
    title: str = "",
) -> LifecycleEvent:
    """Manual lifecycle update (e.g. mark accepted)."""
    await IntelligenceStore.ensure_tables(session)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    ev = LifecycleEvent(
        rec_id=rec_id,
        scan_id=scan_id,
        status=status,
        title=title,
        detected_at=now,
        metadata={"source": "manual"},
    )
    await _persist_event(session, ev)
    await session.commit()
    return ev


async def lifecycle_summary(session: AsyncSession, scan_id: str) -> dict[str, int]:
    events = await IntelligenceStore.lifecycle_for_scan(session, scan_id=scan_id, limit=500)
    counts: dict[str, int] = {}
    for e in events:
        st = e.get("status") or "unknown"
        counts[st] = counts.get(st, 0) + 1
    return counts


async def _rec_map(session: AsyncSession, scan_id: str) -> dict[str, dict]:
    rec = qualify("enterprise_recommendations")
    rows = await session.execute(
        text(f"""
            SELECT rec_id, title, priority, category, estimated_monthly_savings_inr
            FROM {rec}
            WHERE scan_id = :sid
        """),
        {"sid": scan_id},
    )
    return {r["rec_id"]: dict(r) for r in rows.mappings().all()}


async def _persist_event(session: AsyncSession, ev: LifecycleEvent) -> None:
    try:
        await IntelligenceStore.append_lifecycle_event(session, ev.to_dict())
    except Exception:
        log.debug("intelligence.lifecycle.duplicate_skip", rec_id=ev.rec_id, status=ev.status)
