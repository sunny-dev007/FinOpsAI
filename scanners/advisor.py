"""
Advisor Scanner
===============
Fetches Azure Advisor recommendations across all subscriptions.

Categories returned by Advisor:
  Cost | Security | HighAvailability | Performance | OperationalExcellence

Each recommendation includes:
- Impact (High / Medium / Low)
- Affected resource
- Short description + solution
- Potential savings (for Cost category)

Uses paginated list API with nextLink continuation.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any, Optional

from azure.mgmt.advisor import AdvisorManagementClient
from azure.mgmt.advisor.models import ResourceRecommendationBase

from config.settings import get_settings
from db.connection import get_session
from db.repository import upsert_recommendations
from utils.auth import resolve_credential_for_tenant
from utils.logger import bind_scan_context, get_logger
from utils.retry import azure_retry_sync

log = get_logger(__name__)


# ── recommendation parser ──────────────────────────────────────────────────────

def _parse_recommendation(
    rec: ResourceRecommendationBase,
    subscription_id: str,
) -> dict:
    """
    Transform an Advisor SDK object into a resource_recommendations dict.
    """
    # Extract resource info from the recommendation's resourceMetadata
    rm = getattr(rec, "resource_metadata", None)
    resource_id: Optional[str] = None
    resource_group: Optional[str] = None
    resource_name: Optional[str] = None
    resource_type: Optional[str] = None

    if rm:
        resource_id = getattr(rm, "resource_id", None)
        if resource_id:
            parts = resource_id.split("/")
            try:
                rg_idx = [p.lower() for p in parts].index("resourcegroups")
                resource_group = parts[rg_idx + 1]
            except (ValueError, IndexError):
                pass
            resource_name = parts[-1] if parts else None
            if len(parts) >= 8:
                resource_type = "/".join(parts[6:8])

    # Short description
    sd = getattr(rec, "short_description", None)
    problem  = getattr(sd, "problem", None)  if sd else None
    solution = getattr(sd, "solution", None) if sd else None

    # Potential savings (Cost recommendations)
    ext = getattr(rec, "extended_properties", None) or {}
    savings_amount   = None
    savings_currency = None
    savings_freq     = None
    try:
        if "annualSavingsAmount" in ext:
            savings_amount   = float(ext["annualSavingsAmount"])
            savings_currency = ext.get("savingsCurrency")
            savings_freq     = "Annual"
        elif "savingsAmount" in ext:
            savings_amount   = float(ext["savingsAmount"])
            savings_currency = ext.get("savingsCurrency")
            savings_freq     = ext.get("savingsFrequency", "Monthly")
    except (TypeError, ValueError):
        pass

    # Action learn more link
    learn_more = None
    links = getattr(rec, "recommendation_type_id", None)

    # Parse timestamps
    def _parse_dt(dt_val) -> Optional[datetime]:
        if dt_val is None:
            return None
        if isinstance(dt_val, datetime):
            return dt_val.replace(tzinfo=timezone.utc) if dt_val.tzinfo is None else dt_val
        try:
            return datetime.fromisoformat(str(dt_val))
        except Exception:
            return None

    return {
        "recommendation_id":    rec.id or "",
        "name":                 rec.name,
        "subscription_id":      subscription_id,
        "resource_group":       resource_group,
        "resource_id":          resource_id,
        "resource_name":        resource_name,
        "resource_type":        resource_type,
        "category":             str(rec.category) if rec.category else None,
        "impact":               str(rec.impact)   if rec.impact   else None,
        "short_description":    problem,
        "problem":              problem,
        "solution":             solution,
        "savings_amount":       savings_amount,
        "savings_currency":     savings_currency,
        "savings_frequency":    savings_freq,
        "risk":                 str(rec.risk) if getattr(rec, "risk", None) else None,
        "action_link":          learn_more,
        "recommendation_type_id": getattr(rec, "recommendation_type_id", None),
        "last_updated":         _parse_dt(getattr(rec, "last_updated", None)),
        "generated_at":         _parse_dt(getattr(rec, "generated_date", None)),
        "suppressed_until":     None,
        "extended_properties":  dict(ext) if ext else None,
    }


# ── subscription scan ──────────────────────────────────────────────────────────

@azure_retry_sync(max_attempts=3, wait_min=2)
def _list_recommendations_sync(
    client: AdvisorManagementClient,
) -> list[ResourceRecommendationBase]:
    """
    List all recommendations (paginated, follows nextLink automatically).
    """
    all_recs = []
    page = client.recommendations.list()
    for rec in page:
        all_recs.append(rec)
    return all_recs


async def _fetch_subscription_recommendations(
    subscription_id: str,
    semaphore: asyncio.Semaphore,
    tenant_id: Optional[str] = None,
) -> list[dict]:
    """Fetch and parse all Advisor recommendations for one subscription."""
    async with semaphore:
        log.info("advisor.subscription.start", sub_id=subscription_id, tenant_id=tenant_id)
        credential = resolve_credential_for_tenant(tenant_id)
        client = AdvisorManagementClient(credential, subscription_id)
        loop = asyncio.get_running_loop()

        raw_recs = await loop.run_in_executor(
            None, lambda: _list_recommendations_sync(client)
        )

        parsed = [
            _parse_recommendation(rec, subscription_id)
            for rec in raw_recs
            if rec.id
        ]

        log.info(
            "advisor.subscription.done",
            sub_id=subscription_id,
            recommendations=len(parsed),
        )
        return parsed


# ── main entry point ───────────────────────────────────────────────────────────

async def run_advisor_scan(
    subscription_ids: list[str],
    sub_tenant_map: Optional[dict[str, str]] = None,
) -> dict:
    """
    Fetch Azure Advisor recommendations for all subscriptions.
    """
    cfg = get_settings()  # Fresh read — never use module-level cache
    log.info("advisor_scan.start", subscriptions=len(subscription_ids))
    bind_scan_context(scanner="advisor")

    semaphore = asyncio.Semaphore(cfg.max_concurrent_subscriptions)

    tasks = [
        _fetch_subscription_recommendations(
            sub_id,
            semaphore,
            tenant_id=(sub_tenant_map or {}).get(sub_id),
        )
        for sub_id in subscription_ids
    ]

    results = await asyncio.gather(*tasks, return_exceptions=True)

    all_recommendations: list[dict] = []
    for sub_id, result in zip(subscription_ids, results):
        if isinstance(result, Exception):
            log.error(
                "advisor_scan.subscription_failed",
                sub_id=sub_id,
                error=str(result),
            )
            continue
        all_recommendations.extend(result)

    total_saved = 0
    if all_recommendations:
        async with get_session() as session:
            total_saved = await upsert_recommendations(session, all_recommendations)

    # Summary by category + impact
    by_category: dict[str, int] = {}
    by_impact: dict[str, int] = {}
    for rec in all_recommendations:
        cat = rec.get("category") or "Unknown"
        imp = rec.get("impact") or "Unknown"
        by_category[cat] = by_category.get(cat, 0) + 1
        by_impact[imp]   = by_impact.get(imp, 0) + 1

    summary = {
        "recommendations": total_saved,
        "subscriptions": len(subscription_ids),
        "by_category": by_category,
        "by_impact": by_impact,
    }
    log.info("advisor_scan.complete", **summary)
    return summary
