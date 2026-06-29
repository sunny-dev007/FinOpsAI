"""
Metrics Scanner
===============
Queries Azure Monitor for utilization metrics on every resource
that has a known metric mapping.

Design
------
- Builds a task list of (resource_id, metric_name) pairs from the DB
- Uses asyncio.Semaphore to cap concurrent Monitor API calls
- Queries 3 time windows: 7d, 30d, 60d
- Calculates avg / min / max / p95 per window
- Upserts to resource_metrics

Supported resource types and their metrics are defined in METRIC_MAP.
"""

from __future__ import annotations

import asyncio
import statistics
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from azure.mgmt.monitor import MonitorManagementClient
from config.settings import get_settings
from db.connection import get_session
from db.repository import upsert_metrics
from utils.auth import resolve_credential_for_tenant
from utils.logger import bind_scan_context, get_logger
from utils.retry import azure_retry_sync

log = get_logger(__name__)

# ── metric definitions per resource type ───────────────────────────────────────

METRIC_MAP: dict[str, list[dict]] = {
    "microsoft.web/sites": [
        {"name": "CpuTime",               "aggregation": "Total",   "unit": "Seconds"},
        {"name": "MemoryWorkingSet",       "aggregation": "Average", "unit": "Bytes"},
        {"name": "BytesReceived",          "aggregation": "Total",   "unit": "Bytes"},
        {"name": "BytesSent",              "aggregation": "Total",   "unit": "Bytes"},
        {"name": "Requests",               "aggregation": "Total",   "unit": "Count"},
        {"name": "Http2xx",                "aggregation": "Total",   "unit": "Count"},
        {"name": "Http4xx",                "aggregation": "Total",   "unit": "Count"},
        {"name": "Http5xx",                "aggregation": "Total",   "unit": "Count"},
        {"name": "AverageResponseTime",    "aggregation": "Average", "unit": "Seconds"},
        {"name": "RequestsInApplicationQueue", "aggregation": "Average", "unit": "Count"},
    ],
    "microsoft.web/serverfarms": [
        {"name": "CpuPercentage",    "aggregation": "Average", "unit": "Percent"},
        {"name": "MemoryPercentage", "aggregation": "Average", "unit": "Percent"},
        {"name": "DiskQueueLength",  "aggregation": "Average", "unit": "Count"},
        {"name": "HttpQueueLength",  "aggregation": "Average", "unit": "Count"},
        {"name": "BytesReceived",    "aggregation": "Total",   "unit": "Bytes"},
        {"name": "BytesSent",        "aggregation": "Total",   "unit": "Bytes"},
    ],
    "microsoft.sql/servers/databases": [
        {"name": "cpu_percent",               "aggregation": "Average", "unit": "Percent"},
        {"name": "dtu_consumption_percent",   "aggregation": "Average", "unit": "Percent"},
        {"name": "storage_percent",           "aggregation": "Average", "unit": "Percent"},
        {"name": "storage",                   "aggregation": "Maximum", "unit": "Bytes"},
        {"name": "connection_successful",     "aggregation": "Total",   "unit": "Count"},
        {"name": "connection_failed",         "aggregation": "Total",   "unit": "Count"},
        {"name": "deadlock",                  "aggregation": "Total",   "unit": "Count"},
        {"name": "sessions_percent",          "aggregation": "Average", "unit": "Percent"},
        {"name": "workers_percent",           "aggregation": "Average", "unit": "Percent"},
    ],
    "microsoft.storage/storageaccounts": [
        {"name": "UsedCapacity",       "aggregation": "Average", "unit": "Bytes"},
        {"name": "Transactions",       "aggregation": "Total",   "unit": "Count"},
        {"name": "Ingress",            "aggregation": "Total",   "unit": "Bytes"},
        {"name": "Egress",             "aggregation": "Total",   "unit": "Bytes"},
        {"name": "SuccessE2ELatency",  "aggregation": "Average", "unit": "Milliseconds"},
        {"name": "Availability",       "aggregation": "Average", "unit": "Percent"},
    ],
    "microsoft.cognitiveservices/accounts": [
        {"name": "SuccessfulCalls",          "aggregation": "Total",   "unit": "Count"},
        {"name": "TotalCalls",               "aggregation": "Total",   "unit": "Count"},
        {"name": "TotalErrors",              "aggregation": "Total",   "unit": "Count"},
        {"name": "Latency",                  "aggregation": "Average", "unit": "Milliseconds"},
        {"name": "ProcessedPromptTokens",    "aggregation": "Total",   "unit": "Count"},
        {"name": "GeneratedCompletionTokens","aggregation": "Total",   "unit": "Count"},
        {"name": "TokenTransaction",         "aggregation": "Total",   "unit": "Count"},
    ],
    "microsoft.search/searchservices": [
        {"name": "SearchLatency",                     "aggregation": "Average", "unit": "Seconds"},
        {"name": "SearchQueriesPerSecond",            "aggregation": "Average", "unit": "CountPerSecond"},
        {"name": "ThrottledSearchQueriesPercentage",  "aggregation": "Average", "unit": "Percent"},
    ],
    "microsoft.keyvault/vaults": [
        {"name": "ServiceApiHit",      "aggregation": "Total",   "unit": "Count"},
        {"name": "ServiceApiLatency",  "aggregation": "Average", "unit": "Milliseconds"},
        {"name": "Availability",       "aggregation": "Average", "unit": "Percent"},
    ],
    "microsoft.operationalinsights/workspaces": [
        {"name": "Average_% Committed Bytes In Use", "aggregation": "Average", "unit": "Percent"},
        {"name": "Average_Available MBytes",          "aggregation": "Average", "unit": "MBytes"},
    ],
    "microsoft.compute/virtualmachines": [
        {"name": "Percentage CPU",               "aggregation": "Average", "unit": "Percent"},
        {"name": "Available Memory Bytes",       "aggregation": "Average", "unit": "Bytes"},
        {"name": "Network In Total",             "aggregation": "Total",   "unit": "Bytes"},
        {"name": "Network Out Total",            "aggregation": "Total",   "unit": "Bytes"},
        {"name": "OS Disk Read Bytes/sec",       "aggregation": "Average", "unit": "BytesPerSecond"},
        {"name": "OS Disk Write Bytes/sec",      "aggregation": "Average", "unit": "BytesPerSecond"},
    ],
    "microsoft.machinelearningservices/workspaces": [
        {"name": "RunCompleted",  "aggregation": "Total",   "unit": "Count"},
        {"name": "RunStarted",    "aggregation": "Total",   "unit": "Count"},
        {"name": "RunFailed",     "aggregation": "Total",   "unit": "Count"},
        {"name": "ActiveCores",   "aggregation": "Average", "unit": "Count"},
        {"name": "ActiveNodes",   "aggregation": "Average", "unit": "Count"},
    ],

    # ── App Insights (classic component metrics) ───────────────────────────────
    # Note: classic component metrics use a different namespace; the Monitor API
    # exposes them under microsoft.insights/components.
    "microsoft.insights/components": [
        {"name": "requests/count",        "aggregation": "Count",   "unit": "Count"},
        {"name": "requests/failed",       "aggregation": "Count",   "unit": "Count"},
        {"name": "requests/duration",     "aggregation": "Average", "unit": "Milliseconds"},
        {"name": "exceptions/count",      "aggregation": "Count",   "unit": "Count"},
        {"name": "availabilityResults/availabilityPercentage",
                                          "aggregation": "Average", "unit": "Percent"},
        {"name": "performanceCounters/requestsPerSecond",
                                          "aggregation": "Average", "unit": "CountPerSecond"},
    ],

    # ── SQL Logical Server (server-level connection metrics) ───────────────────
    "microsoft.sql/servers": [
        {"name": "connection_successful", "aggregation": "Total",   "unit": "Count"},
        {"name": "connection_failed",     "aggregation": "Total",   "unit": "Count"},
    ],

    # ── Static Web Apps (Free tier emits no metrics — kept for completeness) ──
    # Azure Monitor emits no metrics for Static Web Apps on the Free tier.
    # The entry is present so the scanner documents coverage explicitly rather
    # than silently skipping the resource type.
    "microsoft.web/staticsites": [],

    # ── Action Groups (no infrastructure metrics — alerting metadata only) ─────
    "microsoft.insights/actiongroups": [],
}

# Time windows: (label, days, granularity)
TIME_WINDOWS = [
    ("7d",  7,  "PT1H"),
    ("30d", 30, "PT6H"),
    ("60d", 60, "PT12H"),
]


# ── statistics helpers ─────────────────────────────────────────────────────────

def _p95(values: list[float]) -> Optional[float]:
    if not values:
        return None
    sorted_vals = sorted(values)
    idx = max(0, int(len(sorted_vals) * 0.95) - 1)
    return round(sorted_vals[idx], 6)


def _compute_stats(data_points: list[float]) -> dict:
    pts = [v for v in data_points if v is not None]
    if not pts:
        return {"avg_value": None, "min_value": None, "max_value": None,
                "p95_value": None, "total_value": None, "data_points": 0}
    return {
        "avg_value":   round(sum(pts) / len(pts), 6),
        "min_value":   round(min(pts), 6),
        "max_value":   round(max(pts), 6),
        "p95_value":   _p95(pts),
        "total_value": round(sum(pts), 6),
        "data_points": len(pts),
    }


# ── Azure Monitor call ─────────────────────────────────────────────────────────

@azure_retry_sync(max_attempts=3, wait_min=2)
def _fetch_metric(
    client: MonitorManagementClient,
    resource_id: str,
    metric_name: str,
    aggregation: str,
    start: datetime,
    end: datetime,
    interval: str,
) -> Optional[dict]:
    """
    Call Azure Monitor metrics API (synchronous SDK).
    Returns parsed stats dict or None if no data / metric not supported.
    """
    # Azure Monitor API rejects ISO 8601 timestamps that include microseconds.
    # Use strftime with second-level precision and explicit UTC suffix.
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    timespan = f"{start.strftime(fmt)}/{end.strftime(fmt)}"

    try:
        result = client.metrics.list(
            resource_uri=resource_id,
            timespan=timespan,
            interval=interval,
            metricnames=metric_name,
            aggregation=aggregation,
        )
    except Exception as exc:
        status = getattr(exc, "status_code", None)
        if status in (400, 404):
            log.debug(
                "metrics.fetch_skip",
                resource_id=resource_id.split("/")[-1],
                metric=metric_name,
                status=status,
            )
            return None   # metric not available / not supported for this resource
        log.warning(
            "metrics.fetch_error",
            resource_id=resource_id.split("/")[-1],
            metric=metric_name,
            error=str(exc)[:200],
        )
        raise

    values = []
    unit = None

    agg_lower = aggregation.lower()

    for metric in result.value:
        # In azure-mgmt-monitor v6+, metric.unit is a plain string.
        # In older versions it was an enum with a .value attribute.
        # Handle both safely.
        raw_unit = metric.unit
        unit = str(getattr(raw_unit, "value", raw_unit)) if raw_unit else None
        for ts in metric.timeseries:
            for dp in ts.data:
                # Map aggregation name → data point attribute.
                # "Count" is used by Application Insights metrics; it maps to
                # dp.count (NOT dp.total or dp.minimum).
                if agg_lower == "average":
                    v = dp.average
                elif agg_lower == "total":
                    v = dp.total
                elif agg_lower == "maximum":
                    v = dp.maximum
                elif agg_lower == "minimum":
                    v = dp.minimum
                elif agg_lower == "count":
                    v = dp.count
                else:
                    # Fallback: try all aggregation attributes in priority order
                    v = next(
                        (x for x in [dp.average, dp.total, dp.count, dp.maximum, dp.minimum]
                         if x is not None),
                        None,
                    )
                if v is not None:
                    values.append(float(v))

    if not values:
        return None

    stats = _compute_stats(values)
    stats["unit"] = unit
    stats["timeseries_json"] = {"values": values[:500]}  # cap stored series
    return stats


# ── per-resource metric collection ────────────────────────────────────────────

def _make_monitor_client(
    subscription_id: str,
    tenant_id: Optional[str] = None,
) -> MonitorManagementClient:
    """
    Create a MonitorManagementClient with the correct tenant credential.

    Azure Monitor enforces that the access token's issuer must match the
    subscription's home tenant.  If the CLI's active account belongs to a
    different tenant (e.g. a personal account with guest access to a work
    subscription), the generic credential returns the wrong token and Monitor
    rejects it with InvalidAuthenticationTokenTenant.
    """
    return MonitorManagementClient(
        resolve_credential_for_tenant(tenant_id),
        subscription_id,
    )


async def _collect_resource_metrics(
    semaphore: asyncio.Semaphore,
    resource: dict,
    subscription_id: str,
    cfg=None,
    tenant_id: Optional[str] = None,
) -> list[dict]:
    """
    Collect all metrics for a single resource across all time windows.
    Returns list of metric dicts ready to upsert.
    """
    if cfg is None:
        cfg = get_settings()

    rtype = resource["resource_type"].lower()
    metric_defs = METRIC_MAP.get(rtype)
    if not metric_defs:
        return []

    resource_id = resource["resource_id"]
    now = datetime.now(timezone.utc)
    rows: list[dict] = []

    loop = asyncio.get_running_loop()

    # Resolve credential in async context (ContextVar session is not visible in executors).
    client = _make_monitor_client(subscription_id, tenant_id)

    async with semaphore:
        for metric_def in metric_defs:
            for window_label, window_days, interval in TIME_WINDOWS:
                start = now - timedelta(days=window_days)

                stats = await loop.run_in_executor(
                    None,
                    lambda m=metric_def, s=start: _fetch_metric(
                        client,
                        resource_id,
                        m["name"],
                        m["aggregation"],
                        s,
                        now,
                        interval,
                    ),
                )

                if stats is None:
                    continue

                rows.append({
                    "resource_id":          resource_id,
                    "subscription_id":      resource.get("subscription_id", subscription_id),
                    "resource_group":       resource.get("resource_group", ""),
                    "resource_type":        resource.get("resource_type", ""),
                    "resource_name":        resource.get("name", ""),
                    "metric_name":          metric_def["name"],
                    "metric_namespace":     None,
                    "unit":                 stats.get("unit", metric_def.get("unit")),
                    "window_days":          window_days,
                    "window_start":         start,
                    "window_end":           now,
                    "aggregation_interval": interval,
                    **{k: stats.get(k) for k in
                       ["avg_value", "min_value", "max_value", "p95_value",
                        "total_value", "data_points", "timeseries_json"]},
                })

    return rows


# ── main entry point ───────────────────────────────────────────────────────────

async def run_metrics_scan(
    subscription_ids: list[str],
    sub_tenant_map: Optional[dict[str, str]] = None,
) -> dict:
    """
    Scan Azure Monitor metrics for all resources across given subscriptions.

    Parameters
    ----------
    subscription_ids : list[str]
        Subscriptions to scan (already permission-filtered by inventory).
    sub_tenant_map : dict[str, str], optional
        subscription_id → tenant_id mapping.  When provided, the Monitor
        client uses AzureCliCredential(tenant_id=...) to obtain a token
        from the subscription's home tenant — required when the CLI active
        account lives in a different tenant than the subscription.
    """
    cfg = get_settings()
    log.info("metrics_scan.start", subscriptions=len(subscription_ids))
    bind_scan_context(scanner="metrics")

    supported_types   = list(METRIC_MAP.keys())
    type_placeholders = ", ".join(f"'{t}'" for t in supported_types)

    async with get_session() as session:
        from db.schema import qualify
        from db.sql_helpers import execute_sql
        inv = qualify("resource_inventory")
        result = await execute_sql(
            session,
            f"""
                SELECT resource_id, name, resource_type, resource_group,
                       subscription_id, location
                FROM {inv}
                WHERE LOWER(resource_type) IN ({type_placeholders})
                  AND subscription_id IN :sub_ids
            """,
            {"sub_ids": subscription_ids},
            expanding=("sub_ids",),
        )
        resources = [dict(row) for row in result.mappings().all()]

    log.info("metrics_scan.resources_to_scan", count=len(resources))

    if not resources:
        log.warning("metrics_scan.no_resources_found", sub_ids=subscription_ids)
        return {"metrics_rows": 0, "resources_scanned": 0}

    semaphore   = asyncio.Semaphore(cfg.max_concurrent_resources)
    total_metrics = 0
    batch_size  = 100

    by_sub: dict[str, list[dict]] = {}
    for r in resources:
        by_sub.setdefault(r["subscription_id"], []).append(r)

    for sub_id, sub_resources in by_sub.items():
        # Look up this subscription's home tenant (may be None if not provided)
        tenant_id = (sub_tenant_map or {}).get(sub_id)
        log.info(
            "metrics_scan.subscription",
            sub_id=sub_id,
            tenant_id=tenant_id or "not-specified",
            resources=len(sub_resources),
        )

        tasks = [
            _collect_resource_metrics(semaphore, r, sub_id, cfg, tenant_id)
            for r in sub_resources
        ]

        buffer: list[dict] = []
        for coro in asyncio.as_completed(tasks):
            resource_metrics = await coro
            buffer.extend(resource_metrics)

            if len(buffer) >= batch_size:
                async with get_session() as session:
                    n = await upsert_metrics(session, buffer)
                total_metrics += n
                buffer.clear()

        if buffer:
            async with get_session() as session:
                n = await upsert_metrics(session, buffer)
            total_metrics += n

    summary = {"metrics_rows": total_metrics, "resources_scanned": len(resources)}
    log.info("metrics_scan.complete", **summary)
    return summary
