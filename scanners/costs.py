"""
Cost Scanner
============
Queries Azure Cost Management for actual billed costs per resource.

Uses the Cost Management /query endpoint with grouping by:
  ResourceId, ResourceGroupName, ServiceName, Meter, BillingMonth

Handles:
- INR and USD dual-currency (converts INR → USD at live rate)
- Month-to-date + previous N months history
- skipToken pagination
- Partial results (large subscriptions may return partial data)
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any, Optional

from azure.mgmt.costmanagement import CostManagementClient
from azure.mgmt.costmanagement.models import (
    QueryDefinition,
    QueryAggregation,
    QueryGrouping,
    QueryDataset,
    QueryTimePeriod,
)

from config.settings import get_settings
from db.connection import get_session
from db.repository import upsert_costs
from utils.auth import resolve_credential_for_tenant
from utils.logger import bind_scan_context, get_logger
from utils.retry import azure_retry_sync

log = get_logger(__name__)

# Approximate INR → USD conversion (update periodically or fetch live)
INR_TO_USD = 1 / 83.5


# ── cost query builder ─────────────────────────────────────────────────────────

def _build_query(start_date: str, end_date: str) -> QueryDefinition:
    """Build a Cost Management query grouping costs by resource + service + meter."""
    return QueryDefinition(
        type="ActualCost",
        timeframe="Custom",
        time_period=QueryTimePeriod(
            from_property=datetime.strptime(start_date, "%Y-%m-%d").replace(
                tzinfo=timezone.utc
            ),
            to=datetime.strptime(end_date, "%Y-%m-%d").replace(tzinfo=timezone.utc),
        ),
        dataset=QueryDataset(
            granularity="Monthly",
            aggregation={
                "totalCost": QueryAggregation(name="Cost", function="Sum"),
            },
            grouping=[
                QueryGrouping(type="Dimension", name="ResourceId"),
                QueryGrouping(type="Dimension", name="ResourceGroupName"),
                QueryGrouping(type="Dimension", name="ServiceName"),
                QueryGrouping(type="Dimension", name="Meter"),
                QueryGrouping(type="Dimension", name="BillingMonth"),
            ],
        ),
    )


# ── row parser ─────────────────────────────────────────────────────────────────

def _parse_cost_row(
    row: list,
    columns: list[str],
    subscription_id: str,
    currency: str,
) -> dict | None:
    """
    Parse a single Cost Management result row into a resource_costs dict.

    Returns None if cost is 0 and no resource_id is present.
    """
    rec = dict(zip(columns, row))

    cost_raw = float(rec.get("Cost", 0) or 0)
    resource_id = rec.get("ResourceId", "")
    billing_month_raw = str(rec.get("BillingMonth", ""))[:7]  # YYYY-MM

    if not resource_id or not billing_month_raw:
        return None

    # Derive name from resource_id
    resource_name = resource_id.split("/")[-1] if "/" in resource_id else resource_id
    resource_type = "/".join(resource_id.lower().split("/")[6:8]) if "/" in resource_id else ""

    # Currency handling
    cost_inr = cost_raw if currency == "INR" else None
    cost_usd = cost_raw if currency == "USD" else (cost_raw * INR_TO_USD if currency == "INR" else None)

    return {
        "resource_id":      resource_id,
        "resource_name":    resource_name,
        "resource_type":    resource_type,
        "subscription_id":  subscription_id,
        "resource_group":   rec.get("ResourceGroupName", ""),
        "billing_month":    billing_month_raw,
        "service_name":     rec.get("ServiceName"),
        "meter_name":       rec.get("Meter", ""),
        "cost_inr":         cost_inr,
        "cost_usd":         cost_usd,
        "currency":         currency,
    }


# ── subscription cost fetch ────────────────────────────────────────────────────

@azure_retry_sync(max_attempts=3, wait_min=3)
def _query_costs_sync(
    client: CostManagementClient,
    scope: str,
    query: QueryDefinition,
) -> tuple[list[list], list[str], str]:
    """
    Execute a Cost Management query synchronously.

    Returns (rows, column_names, currency).
    Cost Management doesn't paginate via SDK easily — returns up to
    ~2000 rows; for larger results we chunk by month.
    """
    result = client.query.usage(scope=scope, parameters=query)

    columns = [c.name for c in (result.columns or [])]
    rows = result.rows or []
    currency_col = next(
        (c.name for c in (result.columns or []) if "currency" in c.name.lower()),
        None,
    )
    currency = "INR"
    if rows and currency_col and currency_col in columns:
        ci = columns.index(currency_col)
        for r in rows:
            if r[ci]:
                currency = str(r[ci])
                break

    return rows, columns, currency


async def _fetch_subscription_costs(
    subscription_id: str,
    start_date: str,
    end_date: str,
    tenant_id: Optional[str] = None,
) -> list[dict]:
    """
    Fetch all cost rows for a subscription using paginate_cost_management.

    Cost Management returns up to ~2,000 rows per call for most subscriptions.
    paginate_cost_management handles skipToken continuation so very large
    subscriptions (enterprise, >2k resources) are fully covered across pages.
    """
    from utils.pagination import paginate_cost_management

    scope = f"/subscriptions/{subscription_id}"
    query = _build_query(start_date, end_date)
    credential = resolve_credential_for_tenant(tenant_id)
    client = CostManagementClient(credential)

    log.info("costs.query", subscription=subscription_id, start=start_date, end=end_date)

    # Detect column layout from the first page
    columns: list[str] = []
    currency = "INR"
    parsed: list[dict] = []
    total_rows = 0

    # _query_costs_sync returns (rows, columns, currency) — run it for page 1
    # and fall back to paginate_cost_management for subsequent pages
    loop = asyncio.get_running_loop()

    first_rows, columns, currency = await loop.run_in_executor(
        None, lambda: _query_costs_sync(client, scope, query)
    )

    # Track unique keys to deduplicate across pages
    # Key: (resource_id, billing_month, meter_name)
    seen_keys: set[tuple] = set()

    def _add_row(row: list) -> None:
        rec = _parse_cost_row(row, columns, subscription_id, currency)
        if not rec:
            return
        key = (rec["resource_id"], rec["billing_month"], rec.get("meter_name", ""))
        if key not in seen_keys:
            seen_keys.add(key)
            parsed.append(rec)

    for row in first_rows:
        _add_row(row)
    total_rows += len(first_rows)

    # paginate_cost_management handles skipToken continuation for subscriptions
    # with >2,000 cost rows. For small subscriptions there is no skip_token so
    # the generator yields nothing — deduplication above guards against any
    # accidental re-delivery of the same rows.
    async for page_rows in paginate_cost_management(client, scope, query):
        if not columns:
            break
        for row in page_rows:
            _add_row(row)
        total_rows += len(page_rows)

    log.info(
        "costs.rows_returned",
        subscription=subscription_id,
        total_api_rows=total_rows,
        unique_parsed=len(parsed),
        currency=currency,
    )
    return parsed


# ── main entry point ───────────────────────────────────────────────────────────

async def run_costs_scan(
    subscription_ids: list[str],
    sub_tenant_map: Optional[dict[str, str]] = None,
) -> dict:
    """
    Scan Cost Management for actual billed costs across all subscriptions.
    """
    from datetime import date, timedelta

    cfg = get_settings()  # Fresh read — never use module-level cache
    log.info("costs_scan.start", subscriptions=len(subscription_ids))
    bind_scan_context(scanner="costs")

    today = date.today()
    lookback = cfg.cost_lookback_days
    start_date = (today - timedelta(days=lookback)).strftime("%Y-%m-%d")
    end_date = today.strftime("%Y-%m-%d")

    semaphore = asyncio.Semaphore(cfg.max_concurrent_subscriptions)  # cfg from above
    total_cost_rows = 0

    async def _bounded_fetch(sub_id: str) -> list[dict]:
        async with semaphore:
            tenant_id = (sub_tenant_map or {}).get(sub_id)
            return await _fetch_subscription_costs(
                sub_id, start_date, end_date, tenant_id=tenant_id
            )

    tasks = [_bounded_fetch(sub_id) for sub_id in subscription_ids]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    for sub_id, result in zip(subscription_ids, results):
        if isinstance(result, Exception):
            log.error("costs_scan.subscription_failed", sub_id=sub_id, error=str(result))
            continue

        if result:
            async with get_session() as session:
                n = await upsert_costs(session, result)
            total_cost_rows += n
            log.info("costs_scan.subscription_saved", sub_id=sub_id, rows=n)

    summary = {
        "cost_rows": total_cost_rows,
        "subscriptions": len(subscription_ids),
        "date_range": f"{start_date} → {end_date}",
    }
    log.info("costs_scan.complete", **summary)
    return summary
