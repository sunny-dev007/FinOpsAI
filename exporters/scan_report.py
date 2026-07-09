"""
AI-Ready Scan Report Generator
================================
After each scan completes, queries the database and produces structured files
that any LLM or AI agent can consume directly for infrastructure analysis.

Output files  (written to scan_exports/ in the project root):
  azure_context_latest.md      — Rich Markdown optimised for LLMs (paste → Claude / ChatGPT)
  azure_data_latest.json       — Consolidated machine-readable scan data
  azure_signals_latest.json    — Pre-computed optimisation signals only (used by the dashboard)

Timestamped copies are saved alongside so you have a full audit trail.

Signals computed
----------------
  1. Underutilised compute     CPU avg < 10 % (30 d)  — VMs, App Service Plans
  2. Idle web applications     0 requests in 30 d
  3. Zero-transaction storage  0 transactions in 30 d
  4. High memory pressure      Memory avg > 80 % (30 d)
  5. No-metric resources       Supported types with no telemetry
  6. Top cost drivers          Highest-spend resources
  7. Degraded / unknown state  Failed or null provisioning state
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from db.connection import get_session
from db.schema import qualify
from db.sql_helpers import execute_sql, where_subscriptions
from utils.logger import get_logger

log = get_logger(__name__)

# Resolve scan_exports/ relative to the project root (parent of this file's package)
_PROJECT_ROOT  = Path(__file__).parent.parent
EXPORT_DIR     = _PROJECT_ROOT / "scan_exports"

# Supported resource types that should have metric data
METRICED_TYPES = {
    "microsoft.compute/virtualmachines",
    "microsoft.web/sites",
    "microsoft.web/serverfarms",
    "microsoft.sql/servers/databases",
    "microsoft.storage/storageaccounts",
    "microsoft.cognitiveservices/accounts",
    "microsoft.search/searchservices",
    "microsoft.keyvault/vaults",
}


# ── helpers ────────────────────────────────────────────────────────────────────

def _now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%S")

def _fmt_inr(v) -> str:
    if v is None: return "—"
    return f"₹{float(v):,.2f}"

def _fmt_usd(v) -> str:
    if v is None: return "—"
    return f"${float(v):,.4f}"

def _fmt_pct(v) -> str:
    if v is None: return "—"
    return f"{float(v):.1f}%"


# ── database queries ───────────────────────────────────────────────────────────

async def _query_inventory(session, sub_ids: list[str]) -> list[dict]:
    where, params = where_subscriptions(sub_ids)
    rows = await execute_sql(
        session,
        f"""
            SELECT resource_id, name, resource_type, resource_group,
                   subscription_id, subscription_name, location,
                   sku_name, sku_tier, provisioning_state, tags,
                   last_scanned_at
            FROM {qualify("resource_inventory")}
            {where}
            ORDER BY resource_type, resource_group, name
        """,
        params,
        expanding=("ids",) if sub_ids else (),
    )
    return [dict(r) for r in rows.mappings().all()]


async def _query_rgs(session, sub_ids: list[str]) -> list[dict]:
    where, params = where_subscriptions(sub_ids)
    rows = await execute_sql(
        session,
        f"""
            SELECT name, subscription_name, location, resource_count, provisioning_state
            FROM {qualify("resource_groups")}
            {where}
            ORDER BY name
        """,
        params,
        expanding=("ids",) if sub_ids else (),
    )
    return [dict(r) for r in rows.mappings().all()]


async def _query_metrics(session, sub_ids: list[str]) -> list[dict]:
    """Fetch the 30-day window metrics for signal computation."""
    conditions = ["m.window_days = 30"]
    params: dict = {}
    if sub_ids:
        conditions.append("m.subscription_id IN :ids")
        params["ids"] = sub_ids
    where = "WHERE " + " AND ".join(conditions)
    rows = await execute_sql(
        session,
        f"""
            SELECT m.resource_id, m.resource_name, m.resource_type,
                   m.resource_group, m.subscription_id,
                   m.metric_name, m.unit, m.window_days,
                   m.avg_value, m.min_value, m.max_value, m.p95_value, m.total_value,
                   m.data_points
            FROM {qualify("resource_metrics")} m
            {where}
            ORDER BY m.resource_id, m.metric_name
        """,
        params,
        expanding=("ids",) if sub_ids else (),
    )
    return [dict(r) for r in rows.mappings().all()]


async def _query_costs(session, sub_ids: list[str]) -> list[dict]:
    where, params = where_subscriptions(sub_ids)
    rows = await execute_sql(
        session,
        f"""
            SELECT resource_id, resource_name, resource_type, resource_group,
                   subscription_id, billing_month, service_name, meter_name,
                   cost_inr, cost_usd, currency
            FROM {qualify("resource_costs")}
            {where}
            ORDER BY CASE WHEN cost_inr IS NULL THEN 1 ELSE 0 END, cost_inr DESC
        """,
        params,
        expanding=("ids",) if sub_ids else (),
    )
    return [dict(r) for r in rows.mappings().all()]


# ── signal computation ─────────────────────────────────────────────────────────

def _compute_signals(
    inventory: list[dict],
    metrics: list[dict],
    costs: list[dict],
) -> dict:
    """
    Pre-compute optimisation signals from raw scan data.
    Returns a dict of categorised signal lists.
    """

    # Index metrics by resource_id → {metric_name: row}
    metric_idx: dict[str, dict[str, dict]] = {}
    for m in metrics:
        rid = m["resource_id"]
        if rid not in metric_idx:
            metric_idx[rid] = {}
        metric_idx[rid][m["metric_name"].lower()] = m

    # Index costs by resource_id → total INR
    cost_idx: dict[str, float] = {}
    for c in costs:
        rid = c["resource_id"]
        cost_idx[rid] = cost_idx.get(rid, 0.0) + float(c["cost_inr"] or 0)

    signals: dict[str, list[dict]] = {
        "underutilised_compute":  [],
        "idle_web_apps":          [],
        "zero_transaction_storage": [],
        "high_memory_pressure":   [],
        "no_metrics":             [],
        "top_cost_drivers":       [],
        "degraded_state":         [],
    }

    rtype_index: dict[str, list[dict]] = {}
    for r in inventory:
        rt = (r.get("resource_type") or "").lower()
        rtype_index.setdefault(rt, []).append(r)

    # ── 1. Underutilised compute ───────────────────────────────────────────────
    for rt, cpu_metric in [
        ("microsoft.compute/virtualmachines", "percentage cpu"),
        ("microsoft.web/serverfarms",         "cpupercentage"),
    ]:
        for r in rtype_index.get(rt, []):
            rid = r["resource_id"]
            m   = metric_idx.get(rid, {}).get(cpu_metric)
            if m and m.get("avg_value") is not None:
                avg = float(m["avg_value"])
                if avg < 10.0:
                    signals["underutilised_compute"].append({
                        "resource_name":  r["name"],
                        "resource_type":  r["resource_type"],
                        "resource_group": r["resource_group"],
                        "location":       r.get("location", ""),
                        "sku":            r.get("sku_name") or r.get("sku_tier") or "—",
                        "cpu_avg_pct":    round(avg, 2),
                        "cpu_max_pct":    round(float(m.get("max_value") or 0), 2),
                        "data_points":    m.get("data_points", 0),
                        "est_cost_inr":   cost_idx.get(rid),
                        "recommendation": (
                            "Consider downsizing the SKU or shutting down "
                            f"this resource — average CPU {avg:.1f}% over 30 days indicates "
                            "it is significantly over-provisioned."
                        ),
                    })

    # ── 2. Idle web apps (0 requests in 30d) ──────────────────────────────────
    for r in rtype_index.get("microsoft.web/sites", []):
        rid = r["resource_id"]
        m   = metric_idx.get(rid, {}).get("requests")
        if m and (m.get("total_value") or 0) == 0 and (m.get("data_points") or 0) > 0:
            signals["idle_web_apps"].append({
                "resource_name":  r["name"],
                "resource_group": r["resource_group"],
                "location":       r.get("location", ""),
                "sku":            r.get("sku_name") or "—",
                "est_cost_inr":   cost_idx.get(rid),
                "recommendation": (
                    "Zero requests recorded in 30 days. "
                    "Verify if this web app is still needed; consider stopping or deleting it."
                ),
            })

    # ── 3. Zero-transaction storage ───────────────────────────────────────────
    for r in rtype_index.get("microsoft.storage/storageaccounts", []):
        rid = r["resource_id"]
        m   = metric_idx.get(rid, {}).get("transactions")
        if m and (m.get("total_value") or 0) == 0 and (m.get("data_points") or 0) > 0:
            signals["zero_transaction_storage"].append({
                "resource_name":  r["name"],
                "resource_group": r["resource_group"],
                "location":       r.get("location", ""),
                "sku":            r.get("sku_tier") or r.get("sku_name") or "—",
                "est_cost_inr":   cost_idx.get(rid),
                "recommendation": (
                    "No storage transactions in 30 days. "
                    "Review contents — this account may be orphaned or unused."
                ),
            })

    # ── 4. High memory pressure ───────────────────────────────────────────────
    for rt, mem_metric in [
        ("microsoft.web/serverfarms", "memorypercentage"),
        ("microsoft.web/sites",       "memoryworkingset"),
    ]:
        for r in rtype_index.get(rt, []):
            rid = r["resource_id"]
            m   = metric_idx.get(rid, {}).get(mem_metric)
            if m and m.get("avg_value") is not None:
                avg = float(m["avg_value"])
                # Memory working set is in bytes; only flag % metrics here
                if rt == "microsoft.web/serverfarms" and avg > 80.0:
                    signals["high_memory_pressure"].append({
                        "resource_name":  r["name"],
                        "resource_type":  r["resource_type"],
                        "resource_group": r["resource_group"],
                        "metric":         mem_metric,
                        "mem_avg":        round(avg, 2),
                        "mem_p95":        round(float(m.get("p95_value") or 0), 2),
                        "recommendation": (
                            f"Average memory {avg:.1f}% over 30 days. "
                            "Consider scaling up to a higher-tier SKU to prevent OOM conditions."
                        ),
                    })

    # ── 5. Resources in METRICED_TYPES with no metrics at all ─────────────────
    for r in inventory:
        rt  = (r.get("resource_type") or "").lower()
        rid = r["resource_id"]
        if rt in METRICED_TYPES and rid not in metric_idx:
            signals["no_metrics"].append({
                "resource_name":  r["name"],
                "resource_type":  r["resource_type"],
                "resource_group": r["resource_group"],
                "provisioning_state": r.get("provisioning_state"),
                "recommendation": (
                    "No telemetry collected. Resource may be stopped, "
                    "misconfigured, or in a region with Monitor restrictions."
                ),
            })

    # ── 6. Top cost drivers ───────────────────────────────────────────────────
    cost_agg: dict[str, dict] = {}
    for c in costs:
        rid = c["resource_id"]
        if rid not in cost_agg:
            cost_agg[rid] = {
                "resource_name":  c["resource_name"],
                "resource_type":  c["resource_type"],
                "resource_group": c["resource_group"],
                "total_inr":      0.0,
                "total_usd":      0.0,
                "months":         set(),
            }
        cost_agg[rid]["total_inr"] += float(c.get("cost_inr") or 0)
        cost_agg[rid]["total_usd"] += float(c.get("cost_usd") or 0)
        if c.get("billing_month"):
            cost_agg[rid]["months"].add(c["billing_month"])

    top_costs = sorted(cost_agg.values(), key=lambda x: x["total_inr"], reverse=True)[:15]
    for item in top_costs:
        item["months"] = sorted(item["months"])
    signals["top_cost_drivers"] = top_costs

    # ── 7. Degraded / unknown provisioning state ──────────────────────────────
    for r in inventory:
        state = (r.get("provisioning_state") or "").lower()
        if state in ("failed", "canceled") or not state:
            signals["degraded_state"].append({
                "resource_name":      r["name"],
                "resource_type":      r["resource_type"],
                "resource_group":     r["resource_group"],
                "provisioning_state": r.get("provisioning_state") or "Not Reported",
                "recommendation": (
                    "Verify this resource in the Azure portal. "
                    "Failed or unreported provisioning states may indicate deployment issues "
                    "or resources that can no longer be used but are still incurring charges."
                ),
            })

    return signals


# ── Markdown generation ────────────────────────────────────────────────────────

def _priority_label(count: int, thresholds=(1, 5)) -> str:
    if count == 0:        return "✅ None"
    if count <= thresholds[0]: return "🔴 High"
    if count <= thresholds[1]: return "🟡 Medium"
    return "🔵 Low"


def _build_markdown(
    inventory: list[dict],
    rgs: list[dict],
    metrics: list[dict],
    costs: list[dict],
    signals: dict,
    scan_meta: dict,
) -> str:
    lines: list[str] = []
    a = lines.append

    total_inr = sum(float(c.get("cost_inr") or 0) for c in costs)
    total_usd = sum(float(c.get("cost_usd") or 0) for c in costs)
    sub_names = sorted({r.get("subscription_name") or r.get("subscription_id", "") for r in inventory})
    billing_months = sorted({c.get("billing_month", "") for c in costs if c.get("billing_month")})
    cost_range = f"{billing_months[0]} → {billing_months[-1]}" if len(billing_months) > 1 else (billing_months[0] if billing_months else "N/A")

    # ── Header ────────────────────────────────────────────────────────────────
    a("# Azure Infrastructure Scan Report")
    a("")
    a(f"**Generated:** {scan_meta.get('generated_at', _now_utc())}  ")
    a(f"**Subscription(s):** {', '.join(sub_names) or 'All'}  ")
    a(f"**Tool:** Azure FinOps Scanner  ")
    a(f"**Scan Duration:** {scan_meta.get('elapsed_seconds', '—')}s  ")
    a("")
    a("---")
    a("")

    # ── Executive Summary ─────────────────────────────────────────────────────
    a("## 📊 Executive Summary")
    a("")
    a("| Metric | Value |")
    a("|---|---|")
    a(f"| Total Resources | **{len(inventory)}** |")
    a(f"| Resource Groups | **{len(rgs)}** |")
    a(f"| Subscriptions | **{len(sub_names)}** |")
    a(f"| Total Cost (INR) | **{_fmt_inr(total_inr)}** |")
    a(f"| Total Cost (USD) | **{_fmt_usd(total_usd)}** |")
    a(f"| Billing Coverage | {cost_range} |")
    a(f"| Metric Data Points | {len(metrics)} |")
    a(f"| Distinct Resource Types | {len({r['resource_type'] for r in inventory})} |")
    a(f"| Distinct Regions | {len({r['location'] for r in inventory})} |")
    a("")
    a("---")
    a("")

    # ── Optimisation Signals ──────────────────────────────────────────────────
    a("## ⚠️ Optimisation Signals")
    a("")
    a("*Pre-computed from live Azure telemetry. Each signal is a concrete, actionable finding.*")
    a("")

    # Summary table
    sig_summary = [
        ("Underutilised Compute (CPU < 10%, 30d)",      len(signals["underutilised_compute"])),
        ("Idle Web Applications (0 requests, 30d)",      len(signals["idle_web_apps"])),
        ("Zero-Transaction Storage Accounts (30d)",      len(signals["zero_transaction_storage"])),
        ("High Memory Pressure (> 80%, 30d)",            len(signals["high_memory_pressure"])),
        ("Resources With No Telemetry",                  len(signals["no_metrics"])),
        ("Degraded / Unknown Provisioning State",        len(signals["degraded_state"])),
    ]
    a("| Signal | Count | Priority |")
    a("|---|---|---|")
    for label, count in sig_summary:
        a(f"| {label} | {count} | {_priority_label(count)} |")
    a("")

    # ── Underutilised compute
    if signals["underutilised_compute"]:
        a("### 🔴 Underutilised Compute Resources")
        a("")
        a("These resources have very low CPU utilisation over 30 days and are strong candidates for")
        a("right-sizing to a smaller SKU or graceful decommission.")
        a("")
        a("| Resource | Type | SKU | CPU Avg | CPU Max | Est. Monthly Cost |")
        a("|---|---|---|---|---|---|")
        for s in signals["underutilised_compute"]:
            rtype = s["resource_type"].split("/")[-1]
            a(f"| `{s['resource_name']}` ({s['resource_group']}) | {rtype} | {s['sku']} "
              f"| {_fmt_pct(s['cpu_avg_pct'])} | {_fmt_pct(s['cpu_max_pct'])} "
              f"| {_fmt_inr(s.get('est_cost_inr'))} |")
        a("")
        a("> **Recommendation:** Right-size or deallocate. Even dropping one SKU tier can reduce compute costs 30–50%.")
        a("")

    # ── Idle web apps
    if signals["idle_web_apps"]:
        a("### 🟡 Idle Web Applications")
        a("")
        a("| App | Resource Group | SKU | Est. Monthly Cost |")
        a("|---|---|---|---|")
        for s in signals["idle_web_apps"]:
            a(f"| `{s['resource_name']}` | {s['resource_group']} | {s['sku']} | {_fmt_inr(s.get('est_cost_inr'))} |")
        a("")
        a("> **Recommendation:** Stop or delete idle apps. Stopped App Services on Basic+ still incur plan charges — consider moving to Consumption or deleting the plan.")
        a("")

    # ── Zero-transaction storage
    if signals["zero_transaction_storage"]:
        a("### 🟡 Zero-Transaction Storage Accounts")
        a("")
        a("| Storage Account | Resource Group | Tier | Est. Monthly Cost |")
        a("|---|---|---|---|")
        for s in signals["zero_transaction_storage"]:
            a(f"| `{s['resource_name']}` | {s['resource_group']} | {s['sku']} | {_fmt_inr(s.get('est_cost_inr'))} |")
        a("")
        a("> **Recommendation:** Review data contents. If empty or archivable, migrate to Archive tier or delete.")
        a("")

    # ── High memory
    if signals["high_memory_pressure"]:
        a("### 🟡 High Memory Pressure")
        a("")
        a("| Resource | Mem Avg (30d) | Mem P95 |")
        a("|---|---|---|")
        for s in signals["high_memory_pressure"]:
            a(f"| `{s['resource_name']}` ({s['resource_group']}) | {_fmt_pct(s['mem_avg'])} | {_fmt_pct(s['mem_p95'])} |")
        a("")
        a("> **Recommendation:** Scale up to prevent OOM failures in production.")
        a("")

    # ── No metrics
    if signals["no_metrics"]:
        a("### 🔵 Resources Without Telemetry")
        a("")
        a("These resource types should emit metrics but none were collected.")
        a("")
        a("| Resource | Type | State |")
        a("|---|---|---|")
        for s in signals["no_metrics"][:20]:  # cap at 20
            rtype = s["resource_type"].split("/")[-1]
            a(f"| `{s['resource_name']}` ({s['resource_group']}) | {rtype} | {s['provisioning_state'] or '—'} |")
        if len(signals["no_metrics"]) > 20:
            a(f"| *...and {len(signals['no_metrics']) - 20} more* | | |")
        a("")
        a("> **Recommendation:** Check if these resources are stopped. Stopped resources still incur storage costs.")
        a("")

    # ── Degraded state
    if signals["degraded_state"]:
        a("### 🔵 Degraded or Unknown State Resources")
        a("")
        a("| Resource | Type | State |")
        a("|---|---|---|")
        for s in signals["degraded_state"][:20]:
            rtype = s["resource_type"].split("/")[-1]
            a(f"| `{s['resource_name']}` ({s['resource_group']}) | {rtype} | {s['provisioning_state']} |")
        if len(signals["degraded_state"]) > 20:
            a(f"| *...and {len(signals['degraded_state']) - 20} more* | | |")
        a("")

    a("---")
    a("")

    # ── Top Cost Drivers ──────────────────────────────────────────────────────
    a("## 💰 Top Cost Drivers")
    a("")
    if signals["top_cost_drivers"]:
        a("| Resource | Type | Resource Group | Total INR | Total USD | Billing Months |")
        a("|---|---|---|---|---|---|")
        for c in signals["top_cost_drivers"]:
            rtype = (c.get("resource_type") or "").split("/")[-1]
            months = ", ".join(c.get("months", []))
            a(f"| `{c['resource_name']}` | {rtype} | {c['resource_group']} "
              f"| {_fmt_inr(c['total_inr'])} | {_fmt_usd(c['total_usd'])} | {months} |")
    else:
        a("*No billing data available. Ensure the account has Cost Management Reader at subscription level.*")
    a("")
    a("---")
    a("")

    # ── Resource Inventory ────────────────────────────────────────────────────
    a("## 📦 Resource Inventory by Type")
    a("")
    type_groups: dict[str, list[dict]] = {}
    for r in inventory:
        rt = r.get("resource_type", "unknown")
        type_groups.setdefault(rt, []).append(r)

    for rt in sorted(type_groups.keys()):
        resources = type_groups[rt]
        short = rt.split("/")[-1]
        a(f"### {short} ({len(resources)})")
        a("")
        a("| Name | Resource Group | Region | SKU | State |")
        a("|---|---|---|---|---|")
        for r in resources[:30]:  # cap per type to keep file readable
            sku   = r.get("sku_name") or r.get("sku_tier") or "—"
            state = r.get("provisioning_state") or "Not Reported"
            a(f"| `{r['name']}` | {r['resource_group']} | {r.get('location','—')} | {sku} | {state} |")
        if len(resources) > 30:
            a(f"| *...and {len(resources) - 30} more* | | | | |")
        a("")

    a("---")
    a("")

    # ── Performance Metrics Snapshot ──────────────────────────────────────────
    a("## 📈 Performance Metrics Snapshot (30-day average)")
    a("")
    if metrics:
        metric_rows: dict[str, dict] = {}
        for m in metrics:
            key = f"{m['resource_name']}::{m['metric_name']}"
            metric_rows[key] = m

        a("| Resource | Metric | Avg | Min | Max | P95 |")
        a("|---|---|---|---|---|---|")
        shown = 0
        for key in sorted(metric_rows.keys()):
            m = metric_rows[key]
            if shown >= 50: break  # cap
            if m.get("avg_value") is None: continue
            unit  = m.get("unit") or ""
            fmt_v = lambda v: f"{float(v):.2f} {unit}" if v is not None else "—"
            a(f"| `{m['resource_name']}` | {m['metric_name']} "
              f"| {fmt_v(m['avg_value'])} | {fmt_v(m['min_value'])} "
              f"| {fmt_v(m['max_value'])} | {fmt_v(m['p95_value'])} |")
            shown += 1
        if len(metric_rows) > 50:
            a(f"")
            a(f"*...{len(metric_rows) - 50} more metric rows in azure_data_latest.json*")
    else:
        a("*No metrics collected — metrics scan may not have been run or Monitor access is restricted.*")
    a("")
    a("---")
    a("")

    # ── Resource Groups ───────────────────────────────────────────────────────
    a("## 🗂️ Resource Groups")
    a("")
    a("| Name | Subscription | Region | Resources | State |")
    a("|---|---|---|---|---|")
    for rg in rgs:
        sub  = rg.get("subscription_name") or ""
        cnt  = rg.get("resource_count") or "—"
        state = rg.get("provisioning_state") or "—"
        a(f"| {rg['name']} | {sub} | {rg.get('location','—')} | {cnt} | {state} |")
    a("")
    a("---")
    a("")

    # ── AI Analysis Prompt ────────────────────────────────────────────────────
    a("## 🤖 Ready-to-Use AI Analysis Prompt")
    a("")
    a("Copy the text below and paste it into Claude, ChatGPT, or any AI assistant")
    a("**together with this entire document** as context:")
    a("")
    a("```")
    a("You are an Azure cloud cost optimisation and infrastructure expert.")
    a("I have provided you with a complete scan report of my Azure infrastructure above.")
    a("")
    a("Please perform a deep analysis and provide:")
    a("1. A prioritised list of cost optimisation actions with estimated monthly savings")
    a("2. Specific SKU right-sizing recommendations for underutilised resources")
    a("3. Resources that appear to be orphaned or unused (safe to delete)")
    a("4. Security and reliability risks you can identify from the inventory")
    a("5. A 3-month roadmap with quick wins (this week), medium-term (this month), and strategic (this quarter)")
    a("6. Estimated total monthly savings if all recommendations are implemented")
    a("")
    a("Format your response with clear sections, resource names, and specific Azure actions.")
    a("```")
    a("")
    a("---")
    a("")
    a("*Generated by [Azure FinOps Scanner](https://github.com). "
      "Data reflects a point-in-time snapshot — verify in Azure portal before taking action.*")
    a("")

    return "\n".join(lines)


# ── main entry point ───────────────────────────────────────────────────────────

def _schedule_agentic_ingest(scan_id: str, tenant_id: str | None) -> dict[str, Any]:
    """
    Run Qdrant ingest (+ optional knowledge build) without blocking scan completion.

    The web scan page should show "complete" as soon as export files and blob
    archive are done; vector indexing can continue in the background.
    """
    import asyncio

    from agentic.config import auto_ingest_enabled, is_agentic_enabled, qdrant_status

    if not (is_agentic_enabled() and auto_ingest_enabled() and qdrant_status().configured):
        return {}

    async def _run() -> None:
        try:
            from agentic.ingestion.pipeline import run_ingestion

            ingest_result = await run_ingestion(
                scan_id=scan_id,
                tenant_id=tenant_id,
                replace_scan=True,
            )
            log.info(
                "scan_report.agentic_ingest_done",
                scan_id=ingest_result.scan_id,
                chunks=ingest_result.chunks_total,
                upserted=ingest_result.qdrant_upserted,
                error=ingest_result.error,
            )
        except Exception as agentic_exc:
            log.warning("scan_report.agentic_ingest_failed", error=str(agentic_exc)[:300])

    try:
        asyncio.get_running_loop().create_task(_run())
        return {"status": "scheduled", "scan_id": scan_id}
    except RuntimeError:
        return {}


async def _run_agentic_ingest_inline(
    scan_id: str, tenant_id: str | None
) -> dict[str, Any]:
    """Blocking ingest for CLI — same pipeline, awaited to completion."""
    from agentic.config import auto_ingest_enabled, is_agentic_enabled, qdrant_status

    if not (is_agentic_enabled() and auto_ingest_enabled() and qdrant_status().configured):
        return {}
    try:
        from agentic.ingestion.pipeline import run_ingestion

        ingest_result = await run_ingestion(
            scan_id=scan_id,
            tenant_id=tenant_id,
            replace_scan=True,
        )
        log.info(
            "scan_report.agentic_ingest_done",
            scan_id=ingest_result.scan_id,
            chunks=ingest_result.chunks_total,
            upserted=ingest_result.qdrant_upserted,
            error=ingest_result.error,
        )
        return {
            "scan_id": ingest_result.scan_id,
            "chunks_total": ingest_result.chunks_total,
            "qdrant_upserted": ingest_result.qdrant_upserted,
            "elapsed_seconds": ingest_result.elapsed_seconds,
            "error": ingest_result.error,
        }
    except Exception as agentic_exc:
        log.warning("scan_report.agentic_ingest_failed", error=str(agentic_exc)[:300])
        return {"error": str(agentic_exc)[:300]}


async def generate_scan_report(
    subscription_ids: list[str],
    scan_meta: dict | None = None,
    *,
    defer_agentic_ingest: bool = False,
) -> dict:
    """
    Query the database, compute optimisation signals, and write AI-ready files.

    Parameters
    ----------
    subscription_ids : list[str]
        Subscriptions to scope the report to.
    scan_meta : dict, optional
        Extra metadata to embed (elapsed_seconds, steps_done, etc.)

    Returns
    -------
    dict with:
      files_written   : list of absolute file paths
      signals_summary : {signal_name: count}
      generated_at    : ISO timestamp
    """
    meta = scan_meta or {}
    meta.setdefault("generated_at", _now_utc())

    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    stamp      = _stamp()
    results    = {}

    try:
        async with get_session() as session:
            inventory = await _query_inventory(session, subscription_ids)
            rgs       = await _query_rgs(session, subscription_ids)
            metrics   = await _query_metrics(session, subscription_ids)
            costs     = await _query_costs(session, subscription_ids)
    except Exception as exc:
        log.error("scan_report.db_query_failed", error=str(exc))
        return {"error": str(exc), "files_written": []}

    log.info(
        "scan_report.data_loaded",
        inventory=len(inventory), rgs=len(rgs),
        metrics=len(metrics), costs=len(costs),
    )

    # Compute signals
    signals = _compute_signals(inventory, metrics, costs)

    signals_summary = {
        "underutilised_compute":      len(signals["underutilised_compute"]),
        "idle_web_apps":              len(signals["idle_web_apps"]),
        "zero_transaction_storage":   len(signals["zero_transaction_storage"]),
        "high_memory_pressure":       len(signals["high_memory_pressure"]),
        "no_metrics":                 len(signals["no_metrics"]),
        "top_cost_drivers":           len(signals["top_cost_drivers"]),
        "degraded_state":             len(signals["degraded_state"]),
    }

    log.info("scan_report.signals_computed", **signals_summary)

    files_written: list[str] = []
    artifact_contents: dict[str, str] = {}

    def _write(path: Path, content: str, blob_name: str | None = None) -> None:
        path.write_text(content, encoding="utf-8")
        files_written.append(str(path))
        if blob_name:
            artifact_contents[blob_name] = content
        log.info("scan_report.file_written", path=str(path), bytes=len(content))

    # ── 1. Markdown context file ───────────────────────────────────────────────
    try:
        md = _build_markdown(inventory, rgs, metrics, costs, signals, meta)
        _write(EXPORT_DIR / f"azure_context_{stamp}.md", md, "azure_context.md")
        _write(EXPORT_DIR / "azure_context_latest.md", md)
    except Exception as exc:
        log.error("scan_report.markdown_failed", error=str(exc))

    # ── 2. Full JSON data file ─────────────────────────────────────────────────
    try:
        data_payload: dict[str, Any] = {
            "meta":       meta,
            "summary": {
                "total_resources":    len(inventory),
                "total_rgs":          len(rgs),
                "total_subscriptions": len({r.get("subscription_id") for r in inventory}),
                "total_metric_rows":  len(metrics),
                "total_cost_inr":     sum(float(c.get("cost_inr") or 0) for c in costs),
                "total_cost_usd":     sum(float(c.get("cost_usd") or 0) for c in costs),
            },
            "signals":    signals,
            "inventory":  inventory,
            "resource_groups": rgs,
            "costs":      costs[:200],   # top 200 cost rows
            "metrics_sample": metrics[:500],  # sample for large datasets
        }
        js = json.dumps(data_payload, indent=2, default=str)
        _write(EXPORT_DIR / f"azure_data_{stamp}.json", js, "azure_data.json")
        _write(EXPORT_DIR / "azure_data_latest.json", js)
    except Exception as exc:
        log.error("scan_report.json_failed", error=str(exc))

    # Pre-build signals JSON for blob upload (blob status added after upload)
    try:
        sig_pre = json.dumps(
            {
                "scan_id": stamp,
                "generated_at": meta["generated_at"],
                "subscription_ids": subscription_ids,
                "signals_summary": signals_summary,
                "signals": signals,
            },
            indent=2,
            default=str,
        )
        artifact_contents["azure_signals.json"] = sig_pre
    except Exception as exc:
        log.error("scan_report.signals_prepare_failed", error=str(exc))

    # ── 3. Optional: archive to Blob Storage + SQL index row ───────────────────
    blob_result: dict[str, Any] = {"uploaded": False}
    if artifact_contents:
        try:
            from exporters.blob_storage import upload_scan_artifacts
            from config.settings import get_settings

            if get_settings().blob_storage_configured:
                blob_result = await upload_scan_artifacts(
                    scan_id=stamp,
                    artifacts=artifact_contents,
                    subscription_ids=subscription_ids,
                    signals_summary=signals_summary,
                    scan_meta=meta,
                    generated_at=meta.get("generated_at"),
                )
                if blob_result.get("uploaded"):
                    from datetime import datetime, timezone
                    from db.repository import insert_scan_report_index

                    async with get_session() as session:
                        await insert_scan_report_index(
                            session,
                            {
                                "scan_id": stamp,
                                "subscription_ids": subscription_ids,
                                "generated_at": datetime.now(timezone.utc),
                                "signals_summary": signals_summary,
                                "blob_container": blob_result["container"],
                                "blob_prefix": blob_result["blob_prefix"],
                                "manifest_path": blob_result["manifest_path"],
                                "artifact_paths": blob_result.get("artifact_paths"),
                                "elapsed_seconds": meta.get("elapsed_seconds"),
                                "status": "complete",
                            },
                        )
                    log.info(
                        "scan_report.blob_archived",
                        container=blob_result.get("container"),
                        prefix=blob_result.get("blob_prefix"),
                    )
                    settings = get_settings()
                    if settings.ai_search_configured and settings.ai_search_auto_index:
                        try:
                            from integrations.azure_search import run_indexer

                            blob_result["ai_search_indexer"] = await run_indexer()
                        except Exception as idx_exc:
                            log.warning("scan_report.ai_search_indexer_failed", error=str(idx_exc))
                            blob_result["ai_search_indexer"] = {
                                "success": False,
                                "error": str(idx_exc),
                            }
            else:
                log.info("scan_report.blob_skipped", reason="blob storage not configured")
        except Exception as exc:
            log.warning("scan_report.blob_archive_failed", error=str(exc))
            blob_result = {"uploaded": False, "error": str(exc)}

    # ── 4. Signals JSON (includes blob archive status) ─────────────────────────
    try:
        sig_payload = {
            "scan_id":           stamp,
            "generated_at":    meta["generated_at"],
            "subscription_ids": subscription_ids,
            "signals_summary": signals_summary,
            "signals":         signals,
            "blob_storage":    blob_result if blob_result.get("uploaded") else None,
        }
        sig_js = json.dumps(sig_payload, indent=2, default=str)
        _write(EXPORT_DIR / f"azure_signals_{stamp}.json", sig_js, "azure_signals.json")
        _write(EXPORT_DIR / "azure_signals_latest.json", sig_js)
    except Exception as exc:
        log.error("scan_report.signals_json_failed", error=str(exc))

    results = {
        "generated_at":    meta["generated_at"],
        "scan_id":         stamp,
        "files_written":   files_written,
        "signals_summary": signals_summary,
        "export_dir":      str(EXPORT_DIR),
        "blob_storage":    blob_result,
    }
    log.info("scan_report.complete", files=len(files_written), **signals_summary)

    # ── Agentic Phase 2 auto-ingest (opt-in, fully isolated, never raises) ────
    tenant_id = (meta or {}).get("tenant_id")
    if defer_agentic_ingest:
        scheduled = _schedule_agentic_ingest(stamp, tenant_id)
        if scheduled:
            results["agentic_ingestion"] = scheduled
    else:
        inline = await _run_agentic_ingest_inline(stamp, tenant_id)
        if inline:
            results["agentic_ingestion"] = inline

    return results
