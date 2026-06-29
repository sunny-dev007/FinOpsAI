"""
Azure SQL structured search leg.

Searches resource_inventory, resource_costs, and enterprise_recommendations
for keyword matches scoped by subscription / scan metadata filters.
"""

from __future__ import annotations

import hashlib

from sqlalchemy import text

from agentic.retrieval.models import RetrievalFilters, RetrievalHit
from db.connection import get_session
from db.schema import qualify
from db.sql_helpers import bind_expanding
from utils.logger import get_logger

log = get_logger(__name__)


async def sql_search(
    query: str,
    filters: RetrievalFilters,
    *,
    top_k: int = 10,
) -> list[RetrievalHit]:
    """Keyword search across operational + knowledge SQL tables."""
    q = (query or "").strip()
    if not q:
        return []

    hits: list[RetrievalHit] = []
    try:
        async with get_session() as session:
            hits.extend(await _search_inventory(session, q, filters, top_k))
            hits.extend(await _search_costs(session, q, filters, min(top_k, 5)))
            hits.extend(await _search_recommendations(session, q, filters, min(top_k, 5)))
    except Exception as exc:
        log.warning("retrieval.sql.failed", error=str(exc)[:200])
        return []

    # Deduplicate by resource_id / rec_id, cap total
    seen: set[str] = set()
    out: list[RetrievalHit] = []
    for h in sorted(hits, key=lambda x: x.score, reverse=True):
        key = h.metadata.get("resource_id") or h.hit_id
        if key in seen:
            continue
        seen.add(key)
        out.append(h)
        if len(out) >= top_k:
            break

    log.info("retrieval.sql.done", hits=len(out))
    return out


async def _search_inventory(session, query: str, filters: RetrievalFilters, limit: int) -> list[RetrievalHit]:
    inv = qualify("resource_inventory")
    clauses = ["(name LIKE :pat OR resource_type LIKE :pat OR resource_group LIKE :pat)"]
    params: dict = {"pat": f"%{query[:100]}%", "lim": limit}
    if filters.subscription_ids:
        clauses.append("subscription_id IN :subs")
        params["subs"] = filters.subscription_ids
    if filters.resource_types:
        clauses.append("LOWER(resource_type) IN :rtypes")
        params["rtypes"] = [t.lower() for t in filters.resource_types]

    sql = bind_expanding(
        text(f"""
            SELECT TOP (:lim) resource_id, name, resource_type, resource_group,
                   subscription_id, location, provisioning_state, tags
            FROM {inv}
            WHERE {' AND '.join(clauses)}
            ORDER BY last_scanned_at DESC
        """),
        *(["subs"] if filters.subscription_ids else []),
        *(["rtypes"] if filters.resource_types else []),
    )
    rows = await session.execute(sql, params)
    hits: list[RetrievalHit] = []
    for rank, row in enumerate(rows.mappings(), start=1):
        r = dict(row)
        text_blob = (
            f"Resource {r['name']} ({r['resource_type']}) in RG {r['resource_group']}, "
            f"subscription {r['subscription_id']}, location {r['location']}, "
            f"state {r['provisioning_state']}."
        )
        hits.append(
            RetrievalHit(
                hit_id=f"sql:inv:{hashlib.sha256(r['resource_id'].encode()).hexdigest()[:12]}",
                source="sql",
                text=text_blob,
                score=1.0 - rank * 0.05,
                title=r["name"],
                metadata={"resource_id": r["resource_id"], "table": "resource_inventory", "rank": rank},
            )
        )
    return hits


async def _search_costs(session, query: str, filters: RetrievalFilters, limit: int) -> list[RetrievalHit]:
    costs = qualify("resource_costs")
    clauses = ["(resource_name LIKE :pat OR service_name LIKE :pat OR meter_name LIKE :pat)"]
    params: dict = {"pat": f"%{query[:80]}%", "lim": limit}
    if filters.subscription_ids:
        clauses.append("subscription_id IN :subs")
        params["subs"] = filters.subscription_ids
    if filters.billing_months:
        clauses.append("billing_month IN :months")
        params["months"] = filters.billing_months

    sql = bind_expanding(
        text(f"""
            SELECT TOP (:lim) resource_id, resource_name, resource_type, service_name,
                   billing_month, cost_inr, cost_usd
            FROM {costs}
            WHERE {' AND '.join(clauses)}
            ORDER BY cost_inr DESC
        """),
        *(["subs"] if filters.subscription_ids else []),
        *(["months"] if filters.billing_months else []),
    )
    rows = await session.execute(sql, params)
    hits: list[RetrievalHit] = []
    for rank, row in enumerate(rows.mappings(), start=1):
        r = dict(row)
        inr = r.get("cost_inr") or 0
        usd = r.get("cost_usd") or 0
        text_blob = (
            f"Cost: {r['resource_name']} ({r['service_name']}) "
            f"billing month {r['billing_month']}: INR {inr}, USD {usd}."
        )
        hits.append(
            RetrievalHit(
                hit_id=f"sql:cost:{hashlib.sha256((r['resource_id']+r['billing_month']).encode()).hexdigest()[:12]}",
                source="sql",
                text=text_blob,
                score=float(inr or usd or 0) / 10000.0,
                title=r["resource_name"],
                metadata={"resource_id": r["resource_id"], "table": "resource_costs", "rank": rank},
            )
        )
    return hits


async def _search_recommendations(session, query: str, filters: RetrievalFilters, limit: int) -> list[RetrievalHit]:
    rec_t = qualify("enterprise_recommendations")
    clauses = ["(title LIKE :pat OR problem LIKE :pat OR resource_name LIKE :pat)"]
    params: dict = {"pat": f"%{query[:80]}%", "lim": limit}
    if filters.scan_id:
        clauses.append("scan_id = :scan_id")
        params["scan_id"] = filters.scan_id
    if filters.priority:
        clauses.append("priority = :priority")
        params["priority"] = filters.priority
    if filters.enterprise_category:
        clauses.append("category = :category")
        params["category"] = filters.enterprise_category

    sql = text(f"""
        SELECT TOP (:lim) rec_id, title, problem, resource_id, resource_name,
               priority, category, estimated_monthly_savings_inr, evidence_json
        FROM {rec_t}
        WHERE {' AND '.join(clauses)}
        ORDER BY
            CASE priority WHEN 'P0' THEN 0 WHEN 'P1' THEN 1 WHEN 'P2' THEN 2 ELSE 3 END
    """)
    try:
        rows = await session.execute(sql, params)
    except Exception:
        # Table may not exist until knowledge pipeline has run
        return []

    hits: list[RetrievalHit] = []
    for rank, row in enumerate(rows.mappings(), start=1):
        r = dict(row)
        savings = r.get("estimated_monthly_savings_inr") or 0
        text_blob = (
            f"Recommendation [{r.get('priority')}]: {r['title']}. "
            f"Problem: {(r.get('problem') or '')[:300]}. "
            f"Resource: {r.get('resource_name') or 'n/a'}. "
            f"Est. savings INR {savings}/mo."
        )
        hits.append(
            RetrievalHit(
                hit_id=f"sql:rec:{r['rec_id']}",
                source="sql",
                text=text_blob,
                score=1.0 - rank * 0.04,
                title=r["title"],
                metadata={
                    "resource_id": r.get("resource_id"),
                    "rec_id": r["rec_id"],
                    "table": "enterprise_recommendations",
                    "priority": r.get("priority"),
                    "rank": rank,
                },
            )
        )
    return hits
