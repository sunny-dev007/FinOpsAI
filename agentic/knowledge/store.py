"""
Knowledge-layer repository.

All SQL writes for the three Phase 3 tables flow through here. Uses the same
async session factory + schema-qualify helpers as the rest of the codebase so
behaviour is identical on local SQL Edge and on Azure SQL.

Operations are idempotent:
  • Re-ingesting the same scan_id deletes prior knowledge rows for that scan
    first, then re-inserts. (Mirrors the Phase 2 ``replace_scan`` semantics.)
  • `resource_history` is APPEND-ONLY across scan_ids — no scan ever overwrites
    a prior scan_id's history.
"""

from __future__ import annotations

import json
from typing import Iterable, Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from db.schema import qualify
from db.sql_helpers import execute_sql, where_subscriptions
from utils.logger import get_logger

from agentic.knowledge.recommendations import EnterpriseRecommendation
from agentic.knowledge.relationships import ResourceEdge

log = get_logger(__name__)


class KnowledgeStore:
    """Repository for all Phase 3 SQL tables."""

    # ── DDL bootstrap (idempotent — uses CREATE TABLE IF NOT EXISTS pattern) ──

    @staticmethod
    async def ensure_tables(session: AsyncSession) -> None:
        """
        Create the three new tables if they do not already exist.

        We use ``IF NOT EXISTS`` semantics via T-SQL ``IF NOT EXISTS (...) BEGIN ... END``
        rather than SQLAlchemy ``create_all`` because the latter requires the engine
        to inspect the live DB at startup. This keeps schema bootstrap lazy and safe.
        """
        rel       = qualify("resource_relationships")
        history   = qualify("resource_history")
        rec       = qualify("enterprise_recommendations")
        rel_table = "resource_relationships"
        hist_table = "resource_history"
        rec_table = "enterprise_recommendations"

        stmts = [
            f"""
IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = N'{rel_table}')
BEGIN
    CREATE TABLE {rel} (
        id            UNIQUEIDENTIFIER NOT NULL PRIMARY KEY DEFAULT NEWID(),
        scan_id       NVARCHAR(64)     NOT NULL,
        source_id     NVARCHAR(1024)   NOT NULL,
        source_type   NVARCHAR(256)    NULL,
        target_id     NVARCHAR(1024)   NOT NULL,
        target_type   NVARCHAR(256)    NULL,
        rel_type      NVARCHAR(64)     NOT NULL,
        properties    NVARCHAR(MAX)    NULL,
        created_at    DATETIME2        NOT NULL DEFAULT SYSUTCDATETIME(),
        CONSTRAINT uq_rel_scan_source_rel_target
            UNIQUE (scan_id, source_id, rel_type, target_id)
    );
    CREATE INDEX ix_rel_source ON {rel}(source_id);
    CREATE INDEX ix_rel_target ON {rel}(target_id);
    CREATE INDEX ix_rel_scan ON {rel}(scan_id);
    CREATE INDEX ix_rel_type ON {rel}(rel_type);
END
""",
            f"""
IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = N'{hist_table}')
BEGIN
    CREATE TABLE {history} (
        id              UNIQUEIDENTIFIER NOT NULL PRIMARY KEY DEFAULT NEWID(),
        scan_id         NVARCHAR(64)     NOT NULL,
        resource_id     NVARCHAR(1024)   NOT NULL,
        resource_type   NVARCHAR(256)    NULL,
        name            NVARCHAR(256)    NULL,
        subscription_id NVARCHAR(64)     NULL,
        resource_group  NVARCHAR(256)    NULL,
        snapshot_json   NVARCHAR(MAX)    NOT NULL,
        business_md_json NVARCHAR(MAX)   NULL,
        classification_json NVARCHAR(MAX) NULL,
        scanned_at      DATETIME2        NOT NULL DEFAULT SYSUTCDATETIME(),
        CONSTRAINT uq_history_scan_resource UNIQUE (scan_id, resource_id)
    );
    CREATE INDEX ix_history_resource ON {history}(resource_id);
    CREATE INDEX ix_history_scan ON {history}(scan_id);
    CREATE INDEX ix_history_scanned_at ON {history}(scanned_at);
END
""",
            f"""
IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = N'{rec_table}')
BEGIN
    CREATE TABLE {rec} (
        id            UNIQUEIDENTIFIER NOT NULL PRIMARY KEY DEFAULT NEWID(),
        rec_id        NVARCHAR(64)     NOT NULL,
        scan_id       NVARCHAR(64)     NULL,
        source        NVARCHAR(32)     NOT NULL,
        title         NVARCHAR(512)    NOT NULL,
        problem       NVARCHAR(MAX)    NULL,
        resource_id   NVARCHAR(1024)   NULL,
        resource_name NVARCHAR(256)    NULL,
        resource_type NVARCHAR(256)    NULL,
        business_impact   NVARCHAR(16) NULL,
        technical_impact  NVARCHAR(16) NULL,
        cost_impact       NVARCHAR(16) NULL,
        security_impact   NVARCHAR(16) NULL,
        compliance_impact NVARCHAR(16) NULL,
        implementation_steps_json NVARCHAR(MAX) NULL,
        rollback_steps_json       NVARCHAR(MAX) NULL,
        evidence_json             NVARCHAR(MAX) NULL,
        estimated_monthly_savings_inr FLOAT NULL,
        estimated_monthly_savings_usd FLOAT NULL,
        priority   NVARCHAR(8)   NULL,
        category   NVARCHAR(64)  NULL,
        confidence FLOAT         NULL,
        effort     NVARCHAR(16)  NULL,
        timeline   NVARCHAR(32)  NULL,
        tags_json  NVARCHAR(MAX) NULL,
        created_at DATETIME2     NOT NULL DEFAULT SYSUTCDATETIME(),
        CONSTRAINT uq_rec_scan_recid UNIQUE (scan_id, rec_id)
    );
    CREATE INDEX ix_rec_scan ON {rec}(scan_id);
    CREATE INDEX ix_rec_resource ON {rec}(resource_id);
    CREATE INDEX ix_rec_priority ON {rec}(priority);
    CREATE INDEX ix_rec_category ON {rec}(category);
    CREATE INDEX ix_rec_source ON {rec}(source);
END
""",
        ]
        for ddl in stmts:
            await session.execute(text(ddl))
        await session.commit()
        log.info("knowledge.tables.ensured")

    # ── Relationship writes ──────────────────────────────────────────────────

    @staticmethod
    async def replace_relationships(
        session: AsyncSession,
        scan_id: str,
        edges: Iterable[ResourceEdge],
    ) -> int:
        """Delete prior edges for this scan_id, insert the new set."""
        rel = qualify("resource_relationships")
        await session.execute(
            text(f"DELETE FROM {rel} WHERE scan_id = :sid"), {"sid": scan_id}
        )
        inserted = 0
        for e in edges:
            await session.execute(
                text(f"""
                    INSERT INTO {rel}
                        (scan_id, source_id, source_type, target_id, target_type, rel_type, properties)
                    VALUES
                        (:scan_id, :source_id, :source_type, :target_id, :target_type, :rel_type, :properties)
                """),
                {
                    "scan_id":      scan_id,
                    "source_id":    e.source_id,
                    "source_type":  e.source_type,
                    "target_id":    e.target_id,
                    "target_type":  e.target_type,
                    "rel_type":     e.rel_type,
                    "properties":   json.dumps(e.properties or {}, default=str),
                },
            )
            inserted += 1
        await session.commit()
        log.info("knowledge.relationships.replaced", scan_id=scan_id, count=inserted)
        return inserted

    # ── Resource history writes (APPEND-ONLY across scan_ids) ────────────────

    @staticmethod
    async def append_history(
        session: AsyncSession,
        scan_id: str,
        snapshots: list[dict],
    ) -> int:
        """
        Insert one row per resource for this scan. Idempotent within a scan
        thanks to the unique key (scan_id, resource_id) — calling twice in the
        same scan is a no-op (we delete the partial set then re-insert).
        """
        hist = qualify("resource_history")
        # idempotent per scan: clear partial inserts for this scan_id only
        await session.execute(
            text(f"DELETE FROM {hist} WHERE scan_id = :sid"), {"sid": scan_id}
        )
        n = 0
        for snap in snapshots:
            await session.execute(
                text(f"""
                    INSERT INTO {hist}
                        (scan_id, resource_id, resource_type, name,
                         subscription_id, resource_group,
                         snapshot_json, business_md_json, classification_json)
                    VALUES
                        (:scan_id, :resource_id, :resource_type, :name,
                         :subscription_id, :resource_group,
                         :snapshot, :biz, :cls)
                """),
                {
                    "scan_id":         scan_id,
                    "resource_id":     snap.get("resource_id"),
                    "resource_type":   snap.get("resource_type"),
                    "name":            snap.get("name"),
                    "subscription_id": snap.get("subscription_id"),
                    "resource_group":  snap.get("resource_group"),
                    "snapshot":        json.dumps(snap.get("snapshot"), default=str),
                    "biz":             json.dumps(snap.get("business_metadata"), default=str)
                                          if snap.get("business_metadata") else None,
                    "cls":             json.dumps(snap.get("classification"), default=str)
                                          if snap.get("classification") else None,
                },
            )
            n += 1
        await session.commit()
        log.info("knowledge.history.appended", scan_id=scan_id, count=n)
        return n

    # ── Recommendation writes ────────────────────────────────────────────────

    @staticmethod
    async def replace_recommendations(
        session: AsyncSession,
        scan_id: str,
        recs: Iterable[EnterpriseRecommendation],
    ) -> int:
        rec_t = qualify("enterprise_recommendations")
        await session.execute(
            text(f"DELETE FROM {rec_t} WHERE scan_id = :sid"), {"sid": scan_id}
        )
        # Dedupe by rec_id within a scan — multiple sources/signals can converge
        # on the same recommendation (e.g. two SQL `master` databases produce the
        # same hash). Keep the highest-priority occurrence.
        PRIO_RANK = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}
        best: dict[str, EnterpriseRecommendation] = {}
        for r in recs:
            key = r.rec_id
            if key not in best or PRIO_RANK.get(r.priority, 9) < PRIO_RANK.get(best[key].priority, 9):
                best[key] = r
        n = 0
        for r in best.values():
            await session.execute(
                text(f"""
                    INSERT INTO {rec_t}
                        (rec_id, scan_id, source, title, problem,
                         resource_id, resource_name, resource_type,
                         business_impact, technical_impact, cost_impact,
                         security_impact, compliance_impact,
                         implementation_steps_json, rollback_steps_json, evidence_json,
                         estimated_monthly_savings_inr, estimated_monthly_savings_usd,
                         priority, category, confidence, effort, timeline, tags_json)
                    VALUES
                        (:rec_id, :scan_id, :source, :title, :problem,
                         :resource_id, :resource_name, :resource_type,
                         :business_impact, :technical_impact, :cost_impact,
                         :security_impact, :compliance_impact,
                         :impl, :rollback, :evidence,
                         :inr, :usd,
                         :priority, :category, :confidence, :effort, :timeline, :tags)
                """),
                {
                    "rec_id":              r.rec_id,
                    "scan_id":             r.scan_id or scan_id,
                    "source":              r.source,
                    "title":               r.title,
                    "problem":             r.problem,
                    "resource_id":         r.resource_id,
                    "resource_name":       r.resource_name,
                    "resource_type":       r.resource_type,
                    "business_impact":     r.business_impact,
                    "technical_impact":    r.technical_impact,
                    "cost_impact":         r.cost_impact,
                    "security_impact":     r.security_impact,
                    "compliance_impact":   r.compliance_impact,
                    "impl":                json.dumps(r.implementation_steps),
                    "rollback":            json.dumps(r.rollback_steps),
                    "evidence":            json.dumps(r.evidence, default=str),
                    "inr":                 r.estimated_monthly_savings_inr,
                    "usd":                 r.estimated_monthly_savings_usd,
                    "priority":            r.priority,
                    "category":            r.category,
                    "confidence":          r.confidence,
                    "effort":              r.effort,
                    "timeline":            r.timeline,
                    "tags":                json.dumps(r.tags),
                },
            )
            n += 1
        await session.commit()
        log.info("knowledge.recommendations.replaced", scan_id=scan_id, count=n)
        return n

    # ── Reads (used by Phase 3 query endpoints) ──────────────────────────────

    @staticmethod
    async def relationships_for(
        session: AsyncSession,
        *,
        source_id: Optional[str] = None,
        target_id: Optional[str] = None,
        rel_type: Optional[str] = None,
        scan_id: Optional[str] = None,
        limit: int = 200,
    ) -> list[dict]:
        rel = qualify("resource_relationships")
        clauses, params = ["1=1"], {}
        if source_id:
            clauses.append("LOWER(source_id) = LOWER(:source_id)")
            params["source_id"] = source_id
        if target_id:
            clauses.append("LOWER(target_id) = LOWER(:target_id)")
            params["target_id"] = target_id
        if rel_type:
            clauses.append("rel_type = :rel_type")
            params["rel_type"] = rel_type
        if scan_id:
            clauses.append("scan_id = :scan_id")
            params["scan_id"] = scan_id
        params["lim"] = limit
        rows = await session.execute(
            text(f"""
                SELECT source_id, source_type, target_id, target_type, rel_type,
                       properties, scan_id, created_at
                FROM {rel}
                WHERE {' AND '.join(clauses)}
                ORDER BY created_at DESC
                OFFSET 0 ROWS FETCH NEXT :lim ROWS ONLY
            """),
            params,
        )
        return [dict(r) for r in rows.mappings().all()]

    @staticmethod
    async def history_for(
        session: AsyncSession,
        resource_id: str,
        *,
        limit: int = 20,
    ) -> list[dict]:
        hist = qualify("resource_history")
        rows = await session.execute(
            text(f"""
                SELECT scan_id, resource_id, resource_type, name,
                       subscription_id, resource_group,
                       snapshot_json, business_md_json, classification_json,
                       scanned_at
                FROM {hist}
                WHERE LOWER(resource_id) = LOWER(:rid)
                ORDER BY scanned_at DESC
                OFFSET 0 ROWS FETCH NEXT :lim ROWS ONLY
            """),
            {"rid": resource_id, "lim": limit},
        )
        return [dict(r) for r in rows.mappings().all()]

    @staticmethod
    async def recommendations(
        session: AsyncSession,
        *,
        scan_id: Optional[str] = None,
        priority: Optional[str] = None,
        category: Optional[str] = None,
        source: Optional[str] = None,
        limit: int = 100,
    ) -> list[dict]:
        rec_t = qualify("enterprise_recommendations")
        clauses, params = ["1=1"], {"lim": limit}
        if scan_id:
            clauses.append("scan_id = :scan_id"); params["scan_id"] = scan_id
        if priority:
            clauses.append("priority = :priority"); params["priority"] = priority
        if category:
            clauses.append("category = :category"); params["category"] = category
        if source:
            clauses.append("source = :source"); params["source"] = source
        rows = await session.execute(
            text(f"""
                SELECT * FROM {rec_t}
                WHERE {' AND '.join(clauses)}
                ORDER BY
                    CASE priority
                        WHEN 'P0' THEN 0 WHEN 'P1' THEN 1
                        WHEN 'P2' THEN 2 ELSE 3
                    END,
                    estimated_monthly_savings_inr DESC
                OFFSET 0 ROWS FETCH NEXT :lim ROWS ONLY
            """),
            params,
        )
        return [dict(r) for r in rows.mappings().all()]
