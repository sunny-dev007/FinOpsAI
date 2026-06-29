"""
Data access layer — all DB writes go through here.

Uses SQL Server MERGE for upserts so re-runs are idempotent: the same
resource scanned twice updates the row in place.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import (
    ResourceCosts,
    ResourceGroup,
    ResourceInventory,
    ResourceMetrics,
    ResourceRecommendations,
)
from db.schema import SCAN_TABLES, qualify
from utils.logger import get_logger

log = get_logger(__name__)

_MERGE_BATCH_SIZE = 50


# ── helpers ────────────────────────────────────────────────────────────────────

def _now() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_value(value: Any) -> Any:
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, dict):
        return json.dumps(value)
    return value


def _normalize_row(row: dict) -> dict:
    return {key: _normalize_value(val) for key, val in row.items()}


async def _upsert(
    session: AsyncSession,
    model,
    rows: list[dict],
    conflict_cols: list[str],
    update_cols: list[str],
) -> int:
    """
    Bulk upsert helper using SQL Server MERGE.

    Returns number of rows processed.
    """
    if not rows:
        return 0

    table = model.__table__
    table_name = qualify(table.name)
    all_cols = list(rows[0].keys())
    insert_cols = all_cols
    on_clause = " AND ".join(
        f"target.[{col}] = source.[{col}]" for col in conflict_cols
    )
    update_set = ", ".join(
        f"target.[{col}] = source.[{col}]" for col in update_cols
    )
    col_list = ", ".join(f"[{col}]" for col in insert_cols)
    source_col_list = ", ".join(f"[{col}]" for col in insert_cols)
    value_col_list = ", ".join(f"source.[{col}]" for col in insert_cols)

    total = 0
    for batch_start in range(0, len(rows), _MERGE_BATCH_SIZE):
        batch = [_normalize_row(row) for row in rows[batch_start:batch_start + _MERGE_BATCH_SIZE]]
        value_rows: list[str] = []
        params: dict[str, Any] = {}

        for row_idx, row in enumerate(batch):
            placeholders = []
            for col in insert_cols:
                param_name = f"{col}_{row_idx}"
                placeholders.append(f":{param_name}")
                params[param_name] = row[col]
            value_rows.append(f"({', '.join(placeholders)})")

        values_sql = ",\n".join(value_rows)
        merge_sql = f"""
            MERGE INTO {table_name} AS target
            USING (VALUES {values_sql}) AS source ({source_col_list})
            ON {on_clause}
            WHEN MATCHED THEN
                UPDATE SET {update_set}
            WHEN NOT MATCHED THEN
                INSERT ({col_list}) VALUES ({value_col_list});
        """
        result = await session.execute(text(merge_sql), params)
        total += result.rowcount or len(batch)

    return total


# ── resource_groups ───────────────────────────────────────────────────────────

async def upsert_resource_groups(
    session: AsyncSession,
    groups: list[dict],
) -> int:
    """
    Upsert a batch of resource groups into resource_groups.

    Conflict key: resource_group_id.
    """
    now = _now()
    rows = []
    for g in groups:
        rows.append({
            "id":                 uuid4(),
            "resource_group_id":  g["resource_group_id"],
            "name":               g.get("name", ""),
            "subscription_id":    g.get("subscription_id", ""),
            "subscription_name":  g.get("subscription_name"),
            "location":           g.get("location", ""),
            "provisioning_state": g.get("provisioning_state"),
            "managed_by":         g.get("managed_by"),
            "tags":               g.get("tags"),
            "resource_count":     g.get("resource_count"),
            "first_seen_at":      now,
            "last_scanned_at":    now,
        })

    count = await _upsert(
        session,
        ResourceGroup,
        rows,
        conflict_cols=["resource_group_id"],
        update_cols=[
            "name", "subscription_name", "location", "provisioning_state",
            "managed_by", "tags", "resource_count", "last_scanned_at",
        ],
    )
    log.info("db.upsert.resource_groups", count=count)
    return count


# ── resource_inventory ─────────────────────────────────────────────────────────

async def upsert_resources(
    session: AsyncSession,
    resources: list[dict],
) -> int:
    """
    Upsert a batch of resources into resource_inventory.

    ``resources`` must be dicts matching ResourceInventory columns.
    Conflict key: resource_id.
    """
    now = _now()
    rows = []
    for r in resources:
        rows.append({
            "id": uuid4(),
            "resource_id": r["resource_id"],
            "name": r.get("name", ""),
            "resource_type": r.get("resource_type", ""),
            "kind": r.get("kind"),
            "subscription_id": r.get("subscription_id", ""),
            "subscription_name": r.get("subscription_name"),
            "resource_group": r.get("resource_group", ""),
            "location": r.get("location", ""),
            "sku_name": r.get("sku_name"),
            "sku_tier": r.get("sku_tier"),
            "sku_size": r.get("sku_size"),
            "sku_family": r.get("sku_family"),
            "sku_capacity": r.get("sku_capacity"),
            "provisioning_state": r.get("provisioning_state"),
            "power_state": r.get("power_state"),
            "tags": r.get("tags"),
            "raw_properties": r.get("raw_properties"),
            "first_seen_at": now,
            "last_scanned_at": now,
        })

    count = await _upsert(
        session,
        ResourceInventory,
        rows,
        conflict_cols=["resource_id"],
        update_cols=[
            "name", "resource_type", "kind", "subscription_name",
            "resource_group", "location", "sku_name", "sku_tier",
            "sku_size", "sku_family", "sku_capacity", "provisioning_state",
            "power_state", "tags", "raw_properties", "last_scanned_at",
        ],
    )
    log.info("db.upsert.inventory", count=count)
    return count


# ── resource_metrics ───────────────────────────────────────────────────────────

async def upsert_metrics(
    session: AsyncSession,
    metrics: list[dict],
) -> int:
    """
    Upsert a batch of metric rows into resource_metrics.

    Conflict key: (resource_id, metric_name, window_days, window_start).
    """
    now = _now()
    rows = []
    for m in metrics:
        rows.append({
            "id": uuid4(),
            "resource_id": m["resource_id"],
            "subscription_id": m.get("subscription_id", ""),
            "resource_group": m.get("resource_group", ""),
            "resource_type": m.get("resource_type", ""),
            "resource_name": m.get("resource_name", ""),
            "metric_name": m["metric_name"],
            "metric_namespace": m.get("metric_namespace"),
            "unit": m.get("unit"),
            "window_days": m["window_days"],
            "window_start": m["window_start"],
            "window_end": m["window_end"],
            "aggregation_interval": m.get("aggregation_interval"),
            "avg_value": m.get("avg_value"),
            "min_value": m.get("min_value"),
            "max_value": m.get("max_value"),
            "p95_value": m.get("p95_value"),
            "total_value": m.get("total_value"),
            "data_points": m.get("data_points"),
            "timeseries_json": m.get("timeseries_json"),
            "collected_at": now,
        })

    count = await _upsert(
        session,
        ResourceMetrics,
        rows,
        conflict_cols=["resource_id", "metric_name", "window_days", "window_start"],
        update_cols=[
            "unit", "avg_value", "min_value", "max_value",
            "p95_value", "total_value", "data_points",
            "timeseries_json", "collected_at",
        ],
    )
    log.info("db.upsert.metrics", count=count)
    return count


# ── resource_costs ─────────────────────────────────────────────────────────────

async def upsert_costs(
    session: AsyncSession,
    costs: list[dict],
) -> int:
    """
    Upsert a batch of cost rows into resource_costs.

    Conflict key: (resource_id, billing_month, meter_name).
    """
    now = _now()
    rows = []
    for c in costs:
        rows.append({
            "id": uuid4(),
            "resource_id": c["resource_id"],
            "resource_name": c.get("resource_name", ""),
            "resource_type": c.get("resource_type", ""),
            "subscription_id": c.get("subscription_id", ""),
            "resource_group": c.get("resource_group", ""),
            "billing_month": c["billing_month"],
            "billing_period_start": c.get("billing_period_start"),
            "billing_period_end": c.get("billing_period_end"),
            "service_name": c.get("service_name"),
            "meter_name": c.get("meter_name", ""),
            "meter_category": c.get("meter_category"),
            "meter_subcategory": c.get("meter_subcategory"),
            "cost_inr": c.get("cost_inr"),
            "cost_usd": c.get("cost_usd"),
            "currency": c.get("currency"),
            "usage_quantity": c.get("usage_quantity"),
            "usage_unit": c.get("usage_unit"),
            "collected_at": now,
        })

    count = await _upsert(
        session,
        ResourceCosts,
        rows,
        conflict_cols=["resource_id", "billing_month", "meter_name"],
        update_cols=[
            "resource_name", "resource_type", "resource_group",
            "service_name", "meter_category", "meter_subcategory",
            "cost_inr", "cost_usd", "currency",
            "usage_quantity", "usage_unit", "collected_at",
        ],
    )
    log.info("db.upsert.costs", count=count)
    return count


# ── resource_recommendations ───────────────────────────────────────────────────

async def upsert_recommendations(
    session: AsyncSession,
    recommendations: list[dict],
) -> int:
    """
    Upsert a batch of Advisor recommendations into resource_recommendations.

    Conflict key: recommendation_id.
    """
    now = _now()
    rows = []
    for rec in recommendations:
        rows.append({
            "id": uuid4(),
            "recommendation_id": rec["recommendation_id"],
            "name": rec.get("name"),
            "subscription_id": rec.get("subscription_id", ""),
            "resource_group": rec.get("resource_group"),
            "resource_id": rec.get("resource_id"),
            "resource_name": rec.get("resource_name"),
            "resource_type": rec.get("resource_type"),
            "category": rec.get("category"),
            "impact": rec.get("impact"),
            "short_description": rec.get("short_description"),
            "problem": rec.get("problem"),
            "solution": rec.get("solution"),
            "savings_amount": rec.get("savings_amount"),
            "savings_currency": rec.get("savings_currency"),
            "savings_frequency": rec.get("savings_frequency"),
            "risk": rec.get("risk"),
            "action_link": rec.get("action_link"),
            "recommendation_type_id": rec.get("recommendation_type_id"),
            "last_updated": rec.get("last_updated"),
            "generated_at": rec.get("generated_at"),
            "suppressed_until": rec.get("suppressed_until"),
            "extended_properties": rec.get("extended_properties"),
            "collected_at": now,
        })

    count = await _upsert(
        session,
        ResourceRecommendations,
        rows,
        conflict_cols=["recommendation_id"],
        update_cols=[
            "name", "resource_id", "resource_name", "resource_type",
            "category", "impact", "short_description", "problem", "solution",
            "savings_amount", "savings_currency", "savings_frequency",
            "risk", "action_link", "last_updated", "extended_properties",
            "collected_at",
        ],
    )
    log.info("db.upsert.recommendations", count=count)
    return count


# ── scan data management ───────────────────────────────────────────────────────

async def delete_scan_data_for_subscriptions(
    session: AsyncSession,
    subscription_ids: list[str],
) -> dict[str, int]:
    """
    Delete ALL scan data for the given subscriptions from every table.

    Called at the start of each scan so the new run is a clean, authoritative
    snapshot — removes resources / groups / metrics / costs / recommendations
    that no longer exist in Azure.

    Returns a dict of {table_name: rows_deleted}.
    """
    if not subscription_ids:
        return {}

    deleted: dict[str, int] = {}
    for table in SCAN_TABLES:
        stmt = text(
            f"DELETE FROM {qualify(table)} WHERE subscription_id IN :ids"
        ).bindparams(bindparam("ids", expanding=True))
        result = await session.execute(stmt, {"ids": subscription_ids})
        deleted[table] = result.rowcount

    log.info("db.scan_data_deleted", subscriptions=subscription_ids, deleted=deleted)
    return deleted


async def delete_all_scan_data(session: AsyncSession) -> None:
    """
    Truncate every scan table.  Called on logout / account switch so no
    data from a previous Azure account is ever visible to the next one.
    """
    for table in reversed(SCAN_TABLES):
        await session.execute(text(f"TRUNCATE TABLE {qualify(table)}"))

    log.info("db.all_scan_data_cleared")


# ── query helpers ──────────────────────────────────────────────────────────────

async def get_scan_summary(
    session: AsyncSession,
    subscription_ids: list[str] | None = None,
) -> dict:
    """
    Return aggregate counts from all five tables.

    When subscription_ids is supplied, counts are scoped to those subscriptions
    only — ensuring the dashboard shows only the current account's data.
    """
    if subscription_ids:
        where = "WHERE subscription_id IN :ids"
        cost_where = "WHERE subscription_id IN :ids AND (cost_inr > 0 OR cost_usd > 0)"
        params: dict = {"ids": subscription_ids}
        bind = bindparam("ids", expanding=True)
    else:
        where = ""
        cost_where = "WHERE (cost_inr > 0 OR cost_usd > 0)"
        params = {}
        bind = None

    inv = qualify("resource_inventory")
    rg = qualify("resource_groups")
    metrics = qualify("resource_metrics")
    costs = qualify("resource_costs")
    recs = qualify("resource_recommendations")

    summary_sql = f"""
        SELECT
            (SELECT COUNT(*) FROM {inv} {where})          AS total_resources,
            (SELECT COUNT(*) FROM {rg}    {where})          AS total_resource_groups,
            (SELECT COUNT(DISTINCT subscription_id)
               FROM {inv} {where})                        AS total_subscriptions,
            (SELECT COUNT(*) FROM {metrics}   {where})          AS total_metric_rows,
            (SELECT COUNT(*) FROM {costs} {cost_where})           AS total_cost_rows,
            (SELECT COUNT(*) FROM {recs} {where})    AS total_recommendations,
            (SELECT COALESCE(SUM(cost_inr),0)
               FROM {costs} {where})                            AS total_cost_inr,
            (SELECT COALESCE(SUM(cost_usd),0)
               FROM {costs} {where})                            AS total_cost_usd
    """
    stmt = text(summary_sql)
    if bind is not None:
        stmt = stmt.bindparams(bind)

    result = await session.execute(stmt, params)
    row = result.mappings().one()
    return dict(row)


# ── scan report index (blob references) ───────────────────────────────────────

async def insert_scan_report_index(
    session: AsyncSession,
    row: dict,
) -> None:
    """Insert a blob report index row (one per completed scan export)."""
    from db.models import ScanReportIndex

    session.add(ScanReportIndex(**row))
    log.info("db.scan_report_index.inserted", scan_id=row.get("scan_id"))


async def list_scan_reports(
    session: AsyncSession,
    subscription_ids: list[str] | None = None,
    limit: int = 20,
) -> list[dict]:
    """Return recent scan report metadata, optionally filtered by subscription."""
    from db.models import ScanReportIndex

    stmt = (
        text(
            f"SELECT TOP (:limit) * FROM {qualify('scan_report_index')} "
            "ORDER BY generated_at DESC"
        )
    )
    result = await session.execute(stmt, {"limit": limit})
    rows = [dict(r) for r in result.mappings().all()]

    if not subscription_ids:
        return rows

    wanted = set(subscription_ids)
    filtered: list[dict] = []
    for row in rows:
        subs = row.get("subscription_ids") or []
        if isinstance(subs, str):
            subs = json.loads(subs)
        if wanted.intersection(subs):
            filtered.append(row)
    return filtered[:limit]


async def list_recommendations(
    session: AsyncSession,
    subscription_ids: list[str] | None = None,
    categories: list[str] | None = None,
    limit: int = 50,
) -> list[dict]:
    """Return Advisor recommendations, optionally filtered by subscription and category."""
    recs = qualify("resource_recommendations")
    clauses: list[str] = []
    params: dict[str, Any] = {"limit": limit}

    if subscription_ids:
        placeholders = ", ".join(f":sub{i}" for i in range(len(subscription_ids)))
        clauses.append(f"subscription_id IN ({placeholders})")
        for i, sid in enumerate(subscription_ids):
            params[f"sub{i}"] = sid

    if categories:
        placeholders = ", ".join(f":cat{i}" for i in range(len(categories)))
        clauses.append(f"category IN ({placeholders})")
        for i, cat in enumerate(categories):
            params[f"cat{i}"] = cat

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    stmt = text(
        f"SELECT TOP (:limit) * FROM {recs} {where} "
        "ORDER BY CASE impact WHEN 'High' THEN 1 WHEN 'Medium' THEN 2 ELSE 3 END, "
        "savings_amount DESC"
    )
    result = await session.execute(stmt, params)
    return [dict(r) for r in result.mappings().all()]
