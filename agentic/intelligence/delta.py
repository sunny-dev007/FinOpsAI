"""
Delta Engine — compare scans for additions, removals, regressions, and improvements.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from agentic.intelligence.domains import all_domains, classify_domain
from agentic.intelligence.models import DomainDelta, ResourceChange, ScanComparison, ScanSnapshot
from agentic.intelligence.snapshot import capture_scan_snapshot, snapshot_from_row
from agentic.intelligence.store import IntelligenceStore
from db.schema import qualify
from utils.logger import get_logger

log = get_logger(__name__)

_SKIP_FIELDS = {"raw_properties", "first_seen_at", "last_scanned_at", "tags", "last_scanned_at"}


async def compare_scans(
    session: AsyncSession,
    baseline_scan_id: str,
    current_scan_id: str,
) -> ScanComparison:
    """Compare two scans across all intelligence domains."""
    await IntelligenceStore.ensure_tables(session)

    baseline_snap = await _ensure_snapshot(session, baseline_scan_id)
    current_snap = await _ensure_snapshot(session, current_scan_id)

    base_res = await _resource_map(session, baseline_scan_id)
    curr_res = await _resource_map(session, current_scan_id)

    base_ids = set(base_res.keys())
    curr_ids = set(curr_res.keys())
    additions = curr_ids - base_ids
    removals = base_ids - curr_ids
    common = base_ids & curr_ids

    changes: list[ResourceChange] = []

    for rid in additions:
        r = curr_res[rid]
        dom = _resource_domain(r)
        changes.append(ResourceChange(
            resource_id=rid,
            resource_name=r.get("name"),
            resource_type=r.get("resource_type"),
            change_type="addition",
            domain=dom,
            summary=f"New resource: {r.get('name') or rid}",
        ))

    for rid in removals:
        r = base_res[rid]
        dom = _resource_domain(r)
        changes.append(ResourceChange(
            resource_id=rid,
            resource_name=r.get("name"),
            resource_type=r.get("resource_type"),
            change_type="removal",
            domain=dom,
            summary=f"Removed resource: {r.get('name') or rid}",
        ))

    for rid in common:
        diff = _resource_diff(base_res[rid], curr_res[rid])
        if not diff:
            continue
        dom = _resource_domain(curr_res[rid])
        ctype, summary = _classify_change(diff, base_res[rid], curr_res[rid])
        changes.append(ResourceChange(
            resource_id=rid,
            resource_name=curr_res[rid].get("name"),
            resource_type=curr_res[rid].get("resource_type"),
            change_type=ctype,
            domain=dom,
            summary=summary,
            details=diff,
        ))

    domain_deltas = _domain_deltas(baseline_snap, current_snap, changes)

    comparison = ScanComparison(
        baseline_scan_id=baseline_scan_id,
        current_scan_id=current_scan_id,
        resource_changes=changes,
        domain_deltas=domain_deltas,
        summary={
            "additions": len(additions),
            "removals": len(removals),
            "regressions": sum(1 for c in changes if c.change_type == "regression"),
            "improvements": sum(1 for c in changes if c.change_type == "improvement"),
            "resource_count_delta": current_snap.resource_count - baseline_snap.resource_count,
            "savings_delta_inr": round(
                current_snap.total_monthly_savings_inr - baseline_snap.total_monthly_savings_inr, 2,
            ),
            "cost_delta_inr": round(
                current_snap.total_monthly_cost_inr - baseline_snap.total_monthly_cost_inr, 2,
            ),
        },
    )
    log.info(
        "intelligence.delta.compared",
        baseline=baseline_scan_id,
        current=current_scan_id,
        changes=len(changes),
    )
    return comparison


async def _ensure_snapshot(session: AsyncSession, scan_id: str) -> ScanSnapshot:
    row = await IntelligenceStore.get_snapshot(session, scan_id)
    if row:
        return snapshot_from_row(row)
    return await capture_scan_snapshot(session, scan_id)


async def _resource_map(session: AsyncSession, scan_id: str) -> dict[str, dict]:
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
    out: dict[str, dict] = {}
    for r in rows.mappings().all():
        d = dict(r)
        d["snapshot"] = _parse_json(d.pop("snapshot_json", None)) or {}
        d["business_md"] = _parse_json(d.pop("business_md_json", None)) or {}
        d["classification"] = _parse_json(d.pop("classification_json", None)) or {}
        out[d["resource_id"]] = d
    return out


def _resource_domain(r: dict) -> str:
    return classify_domain(
        category=(r.get("classification") or {}).get("primary_category")
        or (r.get("business_md") or {}).get("business_domain"),
        resource_type=r.get("resource_type"),
    )


def _resource_diff(base: dict, curr: dict) -> dict[str, Any]:
    a = base.get("snapshot") or {}
    b = curr.get("snapshot") or {}
    changed: dict[str, Any] = {}
    for k in set(a.keys()) | set(b.keys()):
        if k in _SKIP_FIELDS:
            continue
        if a.get(k) != b.get(k):
            changed[k] = {"from": a.get(k), "to": b.get(k)}
    # Business metadata deltas
    ba = base.get("business_md") or {}
    bb = curr.get("business_md") or {}
    for k in ("security_score", "risk_score", "estimated_monthly_inr", "criticality"):
        if ba.get(k) != bb.get(k):
            changed[f"biz.{k}"] = {"from": ba.get(k), "to": bb.get(k)}
    return changed


def _classify_change(diff: dict, base: dict, curr: dict) -> tuple[str, str]:
    """Heuristic: regression vs improvement."""
    biz_keys = [k for k in diff if k.startswith("biz.")]
    if any(k == "biz.security_score" for k in biz_keys):
        from_v = diff["biz.security_score"]["from"] or 0
        to_v = diff["biz.security_score"]["to"] or 0
        if to_v < from_v:
            return "regression", f"Security score dropped {from_v} → {to_v}"
        return "improvement", f"Security score improved {from_v} → {to_v}"
    if any(k == "biz.risk_score" for k in biz_keys):
        from_v = diff["biz.risk_score"]["from"] or 0
        to_v = diff["biz.risk_score"]["to"] or 0
        if to_v > from_v:
            return "regression", f"Risk score increased {from_v} → {to_v}"
        return "improvement", f"Risk score reduced {from_v} → {to_v}"
    if "provisioning_state" in diff:
        to_state = diff["provisioning_state"].get("to", "")
        if str(to_state).lower() in ("failed", "degraded"):
            return "regression", f"Provisioning state degraded to {to_state}"
    if diff:
        return "improvement", "Resource configuration changed"
    return "unchanged", "No material change"


def _domain_deltas(
    baseline: ScanSnapshot,
    current: ScanSnapshot,
    changes: list[ResourceChange],
) -> list[DomainDelta]:
    base_dom = {d.domain: d for d in baseline.domains}
    curr_dom = {d.domain: d for d in current.domains}
    deltas: list[DomainDelta] = []

    for dom in all_domains():
        b = base_dom.get(dom, None)
        c = curr_dom.get(dom, None)
        dom_changes = [ch for ch in changes if ch.domain == dom]
        dd = DomainDelta(
            domain=dom,
            additions=sum(1 for ch in dom_changes if ch.change_type == "addition"),
            removals=sum(1 for ch in dom_changes if ch.change_type == "removal"),
            regressions=sum(1 for ch in dom_changes if ch.change_type == "regression"),
            improvements=sum(1 for ch in dom_changes if ch.change_type == "improvement"),
            savings_delta_inr=(c.estimated_monthly_savings_inr if c else 0)
            - (b.estimated_monthly_savings_inr if b else 0),
            recommendation_delta=(c.recommendation_count if c else 0)
            - (b.recommendation_count if b else 0),
        )
        if dd.regressions:
            dd.highlights.append(f"{dd.regressions} regression(s) in {dom}")
        if dd.improvements:
            dd.highlights.append(f"{dd.improvements} improvement(s) in {dom}")
        if dd.savings_delta_inr > 0:
            dd.highlights.append(f"INR {dd.savings_delta_inr:,.0f}/mo new savings opportunity")
        deltas.append(dd)
    return deltas


def _parse_json(raw: Any) -> dict | None:
    if raw is None:
        return None
    if isinstance(raw, dict):
        return raw
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
