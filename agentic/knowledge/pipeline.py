"""
Knowledge-layer orchestrator.

Reads the same SQL tables the rest of the platform already uses
(``resource_inventory``, ``resource_costs``, ``resource_recommendations``) plus
optionally the latest AI analysis JSON, and produces:

  1. Classifications for every resource
  2. Business metadata for every resource
  3. Relationship edges (structural + referential + operational)
  4. Enterprise recommendations
  5. Versioned snapshots in resource_history

It is INDEPENDENT of the Phase 2 ingestion pipeline. Running this does NOT
require Qdrant — it only writes to SQL. Phase 2's auto-ingest hook can
optionally call this AFTER it has finished embedding (see ``run_after_ingest``).
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import text

from agentic.knowledge.business_metadata import BusinessMetadataExtractor
from agentic.knowledge.classifier import DocumentClassifier
from agentic.knowledge.recommendations import RecommendationBuilder
from agentic.knowledge.relationships import (
    RelationshipExtractor,
    advisor_edges,
    cost_edges,
)
from agentic.knowledge.store import KnowledgeStore
from db.connection import get_session
from db.schema import qualify
from utils.logger import get_logger

log = get_logger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
EXPORT_DIR = _PROJECT_ROOT / "scan_exports"


# ── Result schema ────────────────────────────────────────────────────────────

@dataclass
class KnowledgeRunResult:
    scan_id: str
    resources_processed: int = 0
    classifications: int = 0
    relationships: int = 0
    business_metadata_records: int = 0
    recommendations: int = 0
    history_appended: int = 0
    elapsed_seconds: float = 0.0
    started_at: str = ""
    finished_at: str = ""
    warnings: list[str] = field(default_factory=list)
    error: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# In-memory cache so /api/agentic/knowledge/status can return last-run snapshot
_LAST_STATUS: dict[str, Any] = {"status": "never_run"}


# ── Orchestrator ─────────────────────────────────────────────────────────────

async def run_knowledge_pipeline(
    *,
    scan_id: Optional[str] = None,
    subscription_ids: Optional[list[str]] = None,
) -> KnowledgeRunResult:
    """
    Build the Enterprise Knowledge Layer for one scan_id.

    Parameters
    ----------
    scan_id : str | None
        Identifier of the scan being knowledge-enriched. When ``None``, a
        timestamp-based ID is generated so runs against ad-hoc data still
        produce a valid version.
    subscription_ids : list[str] | None
        If provided, restricts SQL reads to these subscriptions. Otherwise
        reads everything currently in the inventory.
    """
    started = time.monotonic()
    started_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    sid = scan_id or datetime.now(timezone.utc).strftime("knowledge-%Y%m%dT%H%M%SZ")

    result = KnowledgeRunResult(scan_id=sid, started_at=started_iso)

    classifier = DocumentClassifier()
    biz_extractor = BusinessMetadataExtractor()
    rel_extractor = RelationshipExtractor()
    rec_builder = RecommendationBuilder()

    try:
        async with get_session() as session:
            await KnowledgeStore.ensure_tables(session)

            inv = await _load_inventory(session, subscription_ids)
            cost_idx = await _load_cost_rollups(session, subscription_ids)
            advisor_rows = await _load_advisor(session, subscription_ids)
            advisor_by_resource = _group_advisor_by_resource(advisor_rows)
            signals_payload = _load_signals_file()
            ai_analysis = _load_ai_analysis_file()

            # ── per-resource enrichment ──────────────────────────────────────
            history_records: list[dict] = []
            for r in inv:
                rid = r["resource_id"]
                # Classification — uses inventory row's name + type as proxy text
                cls = classifier.classify(
                    text=f"{r.get('resource_type','')} {r.get('name','')} {r.get('subscription_name','')}",
                    title=r.get("name", ""),
                    breadcrumbs=[r.get("resource_type", ""), r.get("resource_group", "")],
                    advisor_category=(advisor_by_resource.get(rid, [{}])[0].get("category")
                                      if advisor_by_resource.get(rid) else None),
                    signal_category=_signal_category_for_resource(r, signals_payload),
                )
                # Business metadata
                biz = biz_extractor.extract(
                    r,
                    cost_rollup_inr=cost_idx.get(rid),
                    signals_for_resource=_signals_for_resource(r, signals_payload),
                    advisor_for_resource=advisor_by_resource.get(rid, []),
                )
                history_records.append({
                    "resource_id":     rid,
                    "resource_type":   r.get("resource_type"),
                    "name":            r.get("name"),
                    "subscription_id": r.get("subscription_id"),
                    "resource_group":  r.get("resource_group"),
                    "snapshot":        r,
                    "business_metadata": biz.to_dict(),
                    "classification":  cls.to_dict(),
                })
            result.resources_processed = len(inv)
            result.classifications = len(history_records)
            result.business_metadata_records = len(history_records)

            # ── relationships ────────────────────────────────────────────────
            edges = rel_extractor.extract_many(inv, scan_id=sid)
            edges += cost_edges(_cost_iter(cost_idx), scan_id=sid)
            edges += advisor_edges(advisor_rows, scan_id=sid)
            result.relationships = len(edges)

            # ── recommendations ──────────────────────────────────────────────
            recs = []
            recs += rec_builder.from_signals(signals_payload.get("signals", {}), scan_id=sid)
            recs += rec_builder.from_advisor(advisor_rows, scan_id=sid)
            recs += rec_builder.from_ai_analysis(ai_analysis, scan_id=sid)
            result.recommendations = len(recs)

            # ── persist ──────────────────────────────────────────────────────
            await KnowledgeStore.append_history(session, sid, history_records)
            result.history_appended = len(history_records)
            await KnowledgeStore.replace_relationships(session, sid, edges)
            await KnowledgeStore.replace_recommendations(session, sid, recs)

            log.info(
                "knowledge.pipeline.done",
                scan_id=sid,
                resources=result.resources_processed,
                edges=result.relationships,
                recs=result.recommendations,
            )

    except Exception as exc:
        log.exception("knowledge.pipeline.failed")
        result.error = f"{type(exc).__name__}: {exc}"

    return _finalize(result, started)


async def run_after_ingest(scan_id: str) -> KnowledgeRunResult:
    """Public alias used by the Phase 2 auto-ingest hook (Step 3.10)."""
    return await run_knowledge_pipeline(scan_id=scan_id)


def last_status() -> dict[str, Any]:
    return dict(_LAST_STATUS)


# ── Loaders ──────────────────────────────────────────────────────────────────

async def _load_inventory(session, subscription_ids: Optional[list[str]]) -> list[dict]:
    from db.sql_helpers import execute_sql, where_subscriptions
    inv = qualify("resource_inventory")
    where, params = where_subscriptions(subscription_ids or [])
    rows = await execute_sql(
        session,
        f"""SELECT resource_id, name, resource_type, kind,
                   subscription_id, subscription_name, resource_group, location,
                   sku_name, sku_tier, sku_size, sku_family, sku_capacity,
                   provisioning_state, power_state, tags, raw_properties,
                   last_scanned_at
            FROM {inv}
            {where}""",
        params,
        expanding=("ids",) if subscription_ids else (),
    )
    return [dict(r) for r in rows.mappings().all()]


async def _load_cost_rollups(session, subscription_ids: Optional[list[str]]) -> dict[str, float]:
    from db.sql_helpers import execute_sql, where_subscriptions
    costs = qualify("resource_costs")
    where, params = where_subscriptions(subscription_ids or [])
    rows = await execute_sql(
        session,
        f"""SELECT resource_id, SUM(CAST(cost_inr AS FLOAT)) AS total_inr
            FROM {costs}
            {where}
            GROUP BY resource_id""",
        params,
        expanding=("ids",) if subscription_ids else (),
    )
    return {r["resource_id"]: float(r["total_inr"] or 0) for r in rows.mappings().all()}


async def _load_advisor(session, subscription_ids: Optional[list[str]]) -> list[dict]:
    from db.sql_helpers import execute_sql, where_subscriptions
    rec = qualify("resource_recommendations")
    where, params = where_subscriptions(subscription_ids or [])
    rows = await execute_sql(
        session,
        f"""SELECT recommendation_id, resource_id, resource_name, resource_type,
                   category, impact, short_description, problem, solution,
                   savings_amount, savings_currency, savings_frequency,
                   recommendation_type_id
            FROM {rec}
            {where}""",
        params,
        expanding=("ids",) if subscription_ids else (),
    )
    return [dict(r) for r in rows.mappings().all()]


def _group_advisor_by_resource(rows: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for r in rows:
        rid = r.get("resource_id") or ""
        out.setdefault(rid, []).append(r)
    return out


def _load_signals_file() -> dict[str, Any]:
    f = EXPORT_DIR / "azure_signals_latest.json"
    if not f.exists():
        return {}
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _load_ai_analysis_file() -> dict[str, Any]:
    f = EXPORT_DIR / "azure_ai_analysis_latest.json"
    if not f.exists():
        return {}
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _signal_category_for_resource(r: dict, signals_payload: dict) -> str | None:
    """Look up whether this resource appears in any signals list and return category hint."""
    rid_name = (r.get("name") or "").lower()
    signals = signals_payload.get("signals", {}) or {}
    if any(s.get("resource_name", "").lower() == rid_name
           for s in signals.get("underutilised_compute", []) or []):
        return "cost"
    if any(s.get("resource_name", "").lower() == rid_name
           for s in signals.get("idle_web_apps", []) or []):
        return "cost"
    if any(s.get("resource_name", "").lower() == rid_name
           for s in signals.get("high_memory_pressure", []) or []):
        return "utilization"
    if any(s.get("resource_name", "").lower() == rid_name
           for s in signals.get("degraded_state", []) or []):
        return "compliance_security"
    return None


def _signals_for_resource(r: dict, signals_payload: dict) -> list[dict]:
    """Return a list of {kind, ...} dicts describing every signal hit for this resource."""
    out: list[dict] = []
    signals = signals_payload.get("signals", {}) or {}
    name = (r.get("name") or "").lower()
    for kind, items in signals.items():
        if kind == "top_cost_drivers":
            continue   # not a risk signal
        for item in items or []:
            if (item.get("resource_name", "").lower() == name):
                out.append({"kind": kind, **item})
    return out


def _cost_iter(cost_idx: dict[str, float]):
    """Convert cost rollup dict back to iterable of cost-row dicts for edges."""
    return ({"resource_id": rid} for rid in cost_idx.keys() if rid)


def _finalize(result: KnowledgeRunResult, started: float) -> KnowledgeRunResult:
    result.elapsed_seconds = round(time.monotonic() - started, 2)
    result.finished_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    _LAST_STATUS.clear()
    _LAST_STATUS.update(result.to_dict())
    return result
