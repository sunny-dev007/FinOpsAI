"""
Intelligence SQL store — additive tables for scan snapshots and lifecycle events.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from db.schema import qualify
from utils.logger import get_logger

log = get_logger(__name__)


class IntelligenceStore:
    """Repository for Phase 8 continuous intelligence tables."""

    @staticmethod
    async def ensure_tables(session: AsyncSession) -> None:
        snap = qualify("intelligence_scan_snapshots")
        life = qualify("recommendation_lifecycle_events")
        snap_table = "intelligence_scan_snapshots"
        life_table = "recommendation_lifecycle_events"

        stmts = [
            f"""
IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = N'{snap_table}')
BEGIN
    CREATE TABLE {snap} (
        scan_id                   NVARCHAR(64)  NOT NULL PRIMARY KEY,
        captured_at               DATETIME2     NOT NULL DEFAULT SYSUTCDATETIME(),
        resource_count            INT           NOT NULL DEFAULT 0,
        recommendation_count      INT           NOT NULL DEFAULT 0,
        total_monthly_savings_inr FLOAT         NULL,
        total_monthly_cost_inr    FLOAT         NULL,
        domains_json              NVARCHAR(MAX) NULL,
        metadata_json             NVARCHAR(MAX) NULL
    );
    CREATE INDEX ix_intel_snap_captured ON {snap}(captured_at DESC);
END
""",
            f"""
IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = N'{life_table}')
BEGIN
    CREATE TABLE {life} (
        id              UNIQUEIDENTIFIER NOT NULL PRIMARY KEY DEFAULT NEWID(),
        rec_id          NVARCHAR(64)     NOT NULL,
        scan_id         NVARCHAR(64)     NOT NULL,
        status          NVARCHAR(32)     NOT NULL,
        previous_status NVARCHAR(32)     NULL,
        title           NVARCHAR(512)    NULL,
        detected_at     DATETIME2        NOT NULL DEFAULT SYSUTCDATETIME(),
        metadata_json   NVARCHAR(MAX)    NULL,
        CONSTRAINT uq_lifecycle_rec_scan_status UNIQUE (rec_id, scan_id, status)
    );
    CREATE INDEX ix_lifecycle_rec ON {life}(rec_id);
    CREATE INDEX ix_lifecycle_scan ON {life}(scan_id);
    CREATE INDEX ix_lifecycle_status ON {life}(status);
END
""",
        ]
        for stmt in stmts:
            await session.execute(text(stmt))
        await session.commit()
        log.debug("intelligence.tables.ensure.done")

    @staticmethod
    async def upsert_snapshot(session: AsyncSession, payload: dict[str, Any]) -> None:
        snap = qualify("intelligence_scan_snapshots")
        await session.execute(
            text(f"""
                MERGE {snap} AS t
                USING (SELECT :scan_id AS scan_id) AS s
                ON t.scan_id = s.scan_id
                WHEN MATCHED THEN UPDATE SET
                    captured_at = :captured_at,
                    resource_count = :resource_count,
                    recommendation_count = :recommendation_count,
                    total_monthly_savings_inr = :savings,
                    total_monthly_cost_inr = :cost,
                    domains_json = :domains,
                    metadata_json = :metadata
                WHEN NOT MATCHED THEN INSERT
                    (scan_id, captured_at, resource_count, recommendation_count,
                     total_monthly_savings_inr, total_monthly_cost_inr,
                     domains_json, metadata_json)
                VALUES
                    (:scan_id, :captured_at, :resource_count, :recommendation_count,
                     :savings, :cost, :domains, :metadata);
            """),
            {
                "scan_id": payload["scan_id"],
                "captured_at": payload.get("captured_at") or _now(),
                "resource_count": payload.get("resource_count", 0),
                "recommendation_count": payload.get("recommendation_count", 0),
                "savings": payload.get("total_monthly_savings_inr"),
                "cost": payload.get("total_monthly_cost_inr"),
                "domains": json.dumps(payload.get("domains", [])),
                "metadata": json.dumps(payload.get("metadata", {})),
            },
        )
        await session.commit()

    @staticmethod
    async def list_snapshots(session: AsyncSession, *, limit: int = 50) -> list[dict]:
        snap = qualify("intelligence_scan_snapshots")
        rows = await session.execute(
            text(f"""
                SELECT scan_id, captured_at, resource_count, recommendation_count,
                       total_monthly_savings_inr, total_monthly_cost_inr,
                       domains_json, metadata_json
                FROM {snap}
                ORDER BY captured_at DESC
                OFFSET 0 ROWS FETCH NEXT :lim ROWS ONLY
            """),
            {"lim": limit},
        )
        return [_row_snap(dict(r)) for r in rows.mappings().all()]

    @staticmethod
    async def get_snapshot(session: AsyncSession, scan_id: str) -> dict | None:
        snap = qualify("intelligence_scan_snapshots")
        row = await session.execute(
            text(f"SELECT * FROM {snap} WHERE scan_id = :sid"),
            {"sid": scan_id},
        )
        r = row.mappings().first()
        return _row_snap(dict(r)) if r else None

    @staticmethod
    async def append_lifecycle_event(session: AsyncSession, event: dict[str, Any]) -> None:
        life = qualify("recommendation_lifecycle_events")
        await session.execute(
            text(f"""
                INSERT INTO {life}
                    (rec_id, scan_id, status, previous_status, title, detected_at, metadata_json)
                VALUES
                    (:rec_id, :scan_id, :status, :prev, :title, :detected_at, :meta)
            """),
            {
                "rec_id": event["rec_id"],
                "scan_id": event["scan_id"],
                "status": event["status"],
                "prev": event.get("previous_status"),
                "title": event.get("title"),
                "detected_at": event.get("detected_at") or _now(),
                "meta": json.dumps(event.get("metadata") or {}),
            },
        )

    @staticmethod
    async def lifecycle_for_scan(
        session: AsyncSession,
        *,
        scan_id: str | None = None,
        status: str | None = None,
        limit: int = 200,
    ) -> list[dict]:
        life = qualify("recommendation_lifecycle_events")
        clauses, params = ["1=1"], {"lim": limit}
        if scan_id:
            clauses.append("scan_id = :scan_id")
            params["scan_id"] = scan_id
        if status:
            clauses.append("status = :status")
            params["status"] = status
        rows = await session.execute(
            text(f"""
                SELECT rec_id, scan_id, status, previous_status, title, detected_at, metadata_json
                FROM {life}
                WHERE {' AND '.join(clauses)}
                ORDER BY detected_at DESC
                OFFSET 0 ROWS FETCH NEXT :lim ROWS ONLY
            """),
            params,
        )
        out = []
        for r in rows.mappings().all():
            d = dict(r)
            meta = d.pop("metadata_json", None)
            d["metadata"] = _parse_json(meta)
            out.append(d)
        return out


def _row_snap(row: dict) -> dict:
    row["domains"] = _parse_json(row.pop("domains_json", None)) or []
    row["metadata"] = _parse_json(row.pop("metadata_json", None)) or {}
    return row


def _parse_json(raw: Any) -> Any:
    if raw is None:
        return None
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None


def _now() -> datetime:
    return datetime.now(timezone.utc)
