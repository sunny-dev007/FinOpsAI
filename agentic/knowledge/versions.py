"""
Historical scan versioning + simple trend analysis.

Every scan_id is treated as an immutable version. ``resource_history`` is the
underlying SQL store (see ``store.KnowledgeStore.append_history``). This module
provides higher-level convenience queries used by the Phase 3 endpoints and the
upcoming retrieval engine (Phase 4+).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from agentic.knowledge.store import KnowledgeStore
from db.schema import qualify
from utils.logger import get_logger

log = get_logger(__name__)


# ── Public dataclasses ───────────────────────────────────────────────────────

@dataclass
class ResourceVersion:
    """One snapshot of a resource at a specific scan_id."""
    scan_id: str
    scanned_at: datetime | None
    snapshot: dict[str, Any] = field(default_factory=dict)
    business_metadata: dict[str, Any] | None = None
    classification: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "scan_id":           self.scan_id,
            "scanned_at":        self.scanned_at.isoformat() if self.scanned_at else None,
            "snapshot":          self.snapshot,
            "business_metadata": self.business_metadata,
            "classification":    self.classification,
        }


@dataclass
class ResourceTrend:
    """High-level trend rollup for one resource across scans."""
    resource_id: str
    versions: list[ResourceVersion] = field(default_factory=list)
    seen_count: int = 0
    first_seen: datetime | None = None
    last_seen: datetime | None = None
    diffs: list[dict[str, Any]] = field(default_factory=list)  # scan-to-scan deltas

    def to_dict(self) -> dict[str, Any]:
        return {
            "resource_id":  self.resource_id,
            "seen_count":   self.seen_count,
            "first_seen":   self.first_seen.isoformat() if self.first_seen else None,
            "last_seen":    self.last_seen.isoformat() if self.last_seen else None,
            "versions":     [v.to_dict() for v in self.versions],
            "diffs":        list(self.diffs),
        }


# ── Engine ───────────────────────────────────────────────────────────────────

class VersionStore:
    """Read-side helper over ``resource_history``."""

    @staticmethod
    async def list_scan_ids(session: AsyncSession, limit: int = 50) -> list[dict[str, Any]]:
        hist = qualify("resource_history")
        rows = await session.execute(
            text(f"""
                SELECT scan_id,
                       MIN(scanned_at) AS earliest,
                       MAX(scanned_at) AS latest,
                       COUNT(*)        AS resources
                FROM {hist}
                GROUP BY scan_id
                ORDER BY MAX(scanned_at) DESC
                OFFSET 0 ROWS FETCH NEXT :lim ROWS ONLY
            """),
            {"lim": limit},
        )
        return [dict(r) for r in rows.mappings().all()]

    @staticmethod
    async def history(
        session: AsyncSession, resource_id: str, *, limit: int = 20
    ) -> ResourceTrend:
        rows = await KnowledgeStore.history_for(session, resource_id, limit=limit)
        versions = [
            ResourceVersion(
                scan_id=r["scan_id"],
                scanned_at=r.get("scanned_at"),
                snapshot=_safe_json(r.get("snapshot_json")),
                business_metadata=_safe_json(r.get("business_md_json")),
                classification=_safe_json(r.get("classification_json")),
            )
            for r in rows
        ]
        # Order ascending for diffing
        versions_sorted = sorted(versions, key=lambda v: (v.scanned_at or datetime.min))
        diffs: list[dict[str, Any]] = []
        for prev, curr in zip(versions_sorted, versions_sorted[1:]):
            diffs.append(_snapshot_diff(prev, curr))

        trend = ResourceTrend(
            resource_id=resource_id,
            versions=versions,
            seen_count=len(versions),
            first_seen=versions_sorted[0].scanned_at if versions_sorted else None,
            last_seen=versions_sorted[-1].scanned_at if versions_sorted else None,
            diffs=diffs,
        )
        return trend


# ── helpers ──────────────────────────────────────────────────────────────────

def _safe_json(blob: Any) -> dict[str, Any] | None:
    if blob is None:
        return None
    if isinstance(blob, dict):
        return blob
    try:
        return json.loads(blob)
    except Exception:
        return None


def _snapshot_diff(prev: ResourceVersion, curr: ResourceVersion) -> dict[str, Any]:
    """Return only the fields that changed between two snapshots (shallow)."""
    a = prev.snapshot or {}
    b = curr.snapshot or {}
    changed: dict[str, Any] = {}
    keys = set(a.keys()) | set(b.keys())
    SKIP = {"raw_properties", "first_seen_at", "last_scanned_at", "tags"}
    for k in keys:
        if k in SKIP:
            continue
        if a.get(k) != b.get(k):
            changed[k] = {"from": a.get(k), "to": b.get(k)}
    return {
        "from_scan":   prev.scan_id,
        "to_scan":     curr.scan_id,
        "from_at":     prev.scanned_at.isoformat() if prev.scanned_at else None,
        "to_at":       curr.scanned_at.isoformat() if curr.scanned_at else None,
        "changes":     changed,
        "change_count": len(changed),
    }
