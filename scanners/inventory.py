"""
Inventory Scanner
=================
Uses Azure Resource Graph to enumerate ALL resources across ALL subscriptions
with a single KQL query — vastly faster than iterating the ARM API per-RG.

Flow
----
1. Resolve subscriptions: use caller-supplied list (web UI) OR discover via SDK (CLI)
2. Run a paginated Resource Graph query across all subscription IDs at once
3. Parse each row into a ResourceInventory-compatible dict
4. Batch-upsert to PostgreSQL

Permission Requirements
-----------------------
The credential must have at least Reader role on each subscription being scanned.
Resource Graph queries work at the management-group / subscription scope.
"""

from __future__ import annotations

import asyncio
from typing import Any, AsyncGenerator, Optional

import httpx
from azure.mgmt.subscription import SubscriptionClient
from azure.mgmt.resourcegraph import ResourceGraphClient
from azure.mgmt.resourcegraph.models import QueryRequest, QueryRequestOptions

from config.settings import get_settings
from db.connection import get_session
from db.repository import upsert_resource_groups, upsert_resources
from utils.auth import get_credential, group_subscriptions_by_tenant, resolve_credential_for_tenant
from utils.logger import get_logger, bind_scan_context
from utils.retry import azure_retry_sync
from utils.subscriptions import (
    is_scannable_subscription_state,
    resolve_subscription_tenant_map,
)

log = get_logger(__name__)

_RESOURCE_GRAPH_URL = (
    "https://management.azure.com/providers/Microsoft.ResourceGraph/resources"
    "?api-version=2021-03-01"
)

# Resource Graph KQL — resource groups
_RG_QUERY = """
ResourceContainers
| where type == "microsoft.resources/subscriptions/resourcegroups"
| project
    id,
    name,
    location,
    resourceGroup,
    subscriptionId,
    managedBy,
    properties,
    tags
| order by subscriptionId, name asc
"""

# Resource Graph KQL — all resources
_RESOURCE_QUERY = """
Resources
| project
    id,
    name,
    type,
    kind,
    location,
    resourceGroup,
    subscriptionId,
    tenantId,
    sku,
    identity,
    properties,
    tags,
    managedBy
| order by subscriptionId, resourceGroup, name asc
"""


# ── permission check (used from web UI before scan starts) ────────────────────

def _make_resource_graph_client(tenant_id: Optional[str] = None) -> ResourceGraphClient:
    return ResourceGraphClient(resolve_credential_for_tenant(tenant_id or None))


def check_resource_graph_access(
    subscription_ids: list[str],
    sub_tenant_map: Optional[dict[str, str]] = None,
    credential=None,
) -> dict:
    """
    Probe Resource Graph with a minimal query to verify the credential has read
    access on each subscription.  Called from the /api/scan/permission-check
    endpoint and from the subscriptions page "Check Permissions" button.

    Returns:
        accessible: list of sub IDs that responded OK
        denied:     list of sub IDs that returned 401/403
        errors:     list of (sub_id, error_message) for other failures
    """
    accessible, denied, errors = [], [], []
    credential = credential or get_credential()
    resolved_tenants = resolve_subscription_tenant_map(
        credential, subscription_ids, sub_tenant_map
    )

    for sub_id in subscription_ids:
        tenant_id = resolved_tenants.get(sub_id) or None
        try:
            if tenant_id:
                _query_resource_graph_page_rest(
                    credential,
                    "Resources | limit 1 | project id",
                    [sub_id],
                    tenant_id,
                    page_size=1,
                )
            else:
                client = _make_resource_graph_client(None)
                request = QueryRequest(
                    subscriptions=[sub_id],
                    query="Resources | limit 1 | project id",
                    options=QueryRequestOptions(result_format="objectArray", top=1),
                )
                client.resources(request)
            accessible.append(sub_id)
            log.info("permission.ok", sub_id=sub_id, tenant_id=tenant_id)
        except Exception as exc:
            status = getattr(exc, "status_code", None)
            if status in (401, 403):
                denied.append(sub_id)
                log.warning("permission.denied", sub_id=sub_id, status=status)
            else:
                errors.append((sub_id, str(exc)[:300]))
                log.error("permission.error", sub_id=sub_id, error=str(exc)[:300])

    return {"accessible": accessible, "denied": denied, "errors": errors}


# ── subscription listing (CLI path only) ──────────────────────────────────────

@azure_retry_sync(max_attempts=3)
def _list_subscriptions(filter_sub_id: Optional[str] = None) -> list[dict]:
    """
    Return all enabled subscriptions visible to the credential.
    Only called on the CLI path (when no subscription_ids are pre-supplied).
    """
    cfg = get_settings()
    credential = get_credential()
    client = SubscriptionClient(credential)

    subs = []
    for sub in client.subscriptions.list():
        if filter_sub_id and sub.subscription_id != filter_sub_id:
            continue
        if sub.state and not is_scannable_subscription_state(sub.state):
            continue
        subs.append({
            "subscription_id": sub.subscription_id,
            "display_name":    sub.display_name,
            "tenant_id":       getattr(sub, "tenant_id", cfg.azure_tenant_id),
            "state":           str(sub.state),
        })

    log.info("subscriptions.found", count=len(subs))
    return subs


# ── resource graph pagination ──────────────────────────────────────────────────

def _query_resource_graph_page_rest(
    credential,
    query: str,
    subscription_ids: list[str],
    tenant_id: str,
    page_size: int = 1000,
    skip_token: Optional[str] = None,
) -> tuple[list[dict], Optional[str], int]:
    """
    Query Resource Graph via REST with an explicit home-tenant token.

    Avoids SDK clients calling get_token(scope) without tenant_id — the root
    cause of PassthroughTokenValidationFailed for personal Microsoft accounts.
    """
    token = credential.get_token(
        "https://management.azure.com/.default",
        tenant_id=tenant_id,
    )
    options: dict[str, Any] = {"$top": page_size, "resultFormat": "objectArray"}
    if skip_token:
        options["$skipToken"] = skip_token

    body = {
        "subscriptions": subscription_ids,
        "query": query,
        "options": options,
    }
    with httpx.Client(timeout=120.0) as client:
        resp = client.post(
            _RESOURCE_GRAPH_URL,
            headers={
                "Authorization": f"Bearer {token.token}",
                "Content-Type": "application/json",
            },
            json=body,
        )
        resp.raise_for_status()
        payload = resp.json()

    rows = payload.get("data") if isinstance(payload.get("data"), list) else []
    next_token = payload.get("$skipToken")
    total = int(payload.get("totalRecords") or len(rows))
    return rows, next_token, total


async def _paginate_resource_graph_tenant(
    credential,
    query: str,
    subscription_ids: list[str],
    tenant_id: str,
    page_size: int = 1000,
) -> AsyncGenerator[dict, None]:
    """Paginate Resource Graph using REST + explicit tenant-scoped bearer token."""
    skip_token: Optional[str] = None
    page_num = 0
    total = 0

    while True:
        page_num += 1
        current_skip = skip_token
        log.debug(
            "resource_graph.page",
            page=page_num,
            has_token=bool(current_skip),
            subs=subscription_ids,
            tenant=tenant_id,
            transport="rest",
        )

        loop = asyncio.get_running_loop()
        rows, skip_token, total_records = await loop.run_in_executor(
            None,
            lambda st=current_skip: _query_resource_graph_page_rest(
                credential,
                query,
                subscription_ids,
                tenant_id,
                page_size,
                st,
            ),
        )

        log.info(
            "resource_graph.page_result",
            page=page_num,
            page_rows=len(rows),
            total_records=total_records,
            has_next_token=bool(skip_token),
            tenant=tenant_id,
            transport="rest",
        )

        for row in rows:
            yield row
            total += 1

        if not skip_token or not rows:
            break

    log.info("resource_graph.done", total_rows=total, pages=page_num, tenant=tenant_id)


async def _paginate_resource_graph(
    client: ResourceGraphClient,
    query: str,
    subscription_ids: list[str],
    page_size: int = 1000,
) -> AsyncGenerator[dict, None]:
    """
    Paginate Azure Resource Graph using $skipToken continuation.
    Yields individual row dicts.
    """
    skip_token: Optional[str] = None
    page_num   = 0
    total      = 0

    while True:
        page_num += 1
        options = QueryRequestOptions(result_format="objectArray", top=page_size)
        if skip_token:
            options.skip_token = skip_token

        request = QueryRequest(
            subscriptions=subscription_ids,
            query=query,
            options=options,
        )

        log.debug(
            "resource_graph.page",
            page=page_num,
            has_token=bool(skip_token),
            subs=subscription_ids,
        )

        loop = asyncio.get_running_loop()   # use get_running_loop — safe in async context
        response = await loop.run_in_executor(
            None, lambda req=request: client.resources(req)
        )

        rows: list[dict] = response.data if isinstance(response.data, list) else []

        log.info(
            "resource_graph.page_result",
            page=page_num,
            page_rows=len(rows),
            total_records=response.total_records,
            count=response.count,
            has_next_token=bool(getattr(response, "skip_token", None)),
        )

        for row in rows:
            yield row
            total += 1

        skip_token = getattr(response, "skip_token", None)
        if not skip_token or not rows:
            break

    log.info("resource_graph.done", total_rows=total, pages=page_num)


# ── row parsers ────────────────────────────────────────────────────────────────

def _parse_resource_row(row: dict, sub_map: dict[str, str]) -> dict:
    sku   = row.get("sku")   or {}
    props = row.get("properties") or {}
    return {
        "resource_id":        row.get("id", ""),
        "name":               row.get("name", ""),
        "resource_type":      row.get("type", ""),
        "kind":               row.get("kind"),
        "subscription_id":    row.get("subscriptionId", ""),
        "subscription_name":  sub_map.get(row.get("subscriptionId", ""), ""),
        "resource_group":     row.get("resourceGroup", ""),
        "location":           row.get("location", ""),
        "sku_name":           sku.get("name")     if isinstance(sku, dict) else None,
        "sku_tier":           sku.get("tier")     if isinstance(sku, dict) else None,
        "sku_size":           sku.get("size")     if isinstance(sku, dict) else None,
        "sku_family":         sku.get("family")   if isinstance(sku, dict) else None,
        "sku_capacity":       sku.get("capacity") if isinstance(sku, dict) else None,
        "provisioning_state": props.get("provisioningState"),
        "power_state":        _extract_power_state(props),
        "tags":               row.get("tags"),
        "raw_properties":     props,
    }


def _extract_power_state(props: dict) -> Optional[str]:
    for s in props.get("instanceView", {}).get("statuses", []):
        code = s.get("code", "")
        if code.startswith("PowerState/"):
            return code.split("/", 1)[1]
    return None


# ── resource group scan ────────────────────────────────────────────────────────

async def _scan_resource_groups(
    subscription_ids: list[str],
    sub_map: dict[str, str],
    tenant_id: Optional[str],
    credential=None,
    client: Optional[ResourceGraphClient] = None,
) -> int:
    rg_buffer: list[dict] = []

    if tenant_id and credential is not None:
        row_source = _paginate_resource_graph_tenant(
            credential, _RG_QUERY, subscription_ids, tenant_id,
            page_size=get_settings().page_size,
        )
    elif client is not None:
        row_source = _paginate_resource_graph(
            client, _RG_QUERY, subscription_ids,
            page_size=get_settings().page_size,
        )
    else:
        raise ValueError("Either tenant_id+credential or client is required")

    async for row in row_source:
        props = row.get("properties") or {}
        rg_buffer.append({
            "resource_group_id":  row.get("id", ""),
            "name":               row.get("name", ""),
            "subscription_id":    row.get("subscriptionId", ""),
            "subscription_name":  sub_map.get(row.get("subscriptionId", ""), ""),
            "location":           row.get("location", ""),
            "provisioning_state": props.get("provisioningState"),
            "managed_by":         row.get("managedBy"),
            "tags":               row.get("tags"),
            "resource_count":     None,
        })

    if not rg_buffer:
        log.warning("resource_groups.empty", subscription_ids=subscription_ids)
        return 0

    async with get_session() as session:
        count = await upsert_resource_groups(session, rg_buffer)

    log.info("resource_groups.upserted", count=count)
    return count


# ── main entry point ───────────────────────────────────────────────────────────

async def run_inventory_scan(
    subscription_ids: Optional[list[str]] = None,
    sub_name_map: Optional[dict[str, str]] = None,
    sub_tenant_map: Optional[dict[str, str]] = None,
) -> dict[str, Any]:
    """
    Full inventory scan.

    Parameters
    ----------
    subscription_ids : list[str], optional
        Pre-selected subscription IDs from the web UI auth flow.
        When provided, ``_list_subscriptions()`` is NOT called.
        When None (CLI path), subscriptions are auto-discovered.
    sub_name_map : dict[str, str], optional
        subscription_id → display_name for enriching DB rows.
    sub_tenant_map : dict[str, str], optional
        subscription_id → home tenant ID.  Required for personal Microsoft
        accounts where the default token is a passthrough MSA token.

    Returns
    -------
    dict with: subscriptions, resource_groups, resources, subscription_ids
    """
    cfg = get_settings()
    log.info("inventory_scan.start")
    bind_scan_context(scanner="inventory")

    # ── 1. Resolve subscriptions ───────────────────────────────────────────────
    if subscription_ids:
        sub_ids = [s.strip() for s in subscription_ids if s and s.strip()]
        sub_map = sub_name_map or {s: s for s in sub_ids}
        log.info(
            "inventory_scan.subscriptions.from_caller",
            count=len(sub_ids),
            ids=sub_ids,
        )
    else:
        filter_sub_id = cfg.azure_subscription_id
        loop = asyncio.get_running_loop()
        subscriptions = await loop.run_in_executor(
            None, lambda: _list_subscriptions(filter_sub_id=filter_sub_id)
        )
        if not subscriptions:
            log.warning("inventory_scan.no_subscriptions_found")
            return {
                "subscriptions": 0, "resources": 0,
                "resource_groups": 0, "subscription_ids": [],
            }
        sub_ids = [s["subscription_id"] for s in subscriptions]
        sub_map = {s["subscription_id"]: s["display_name"] for s in subscriptions}
        log.info(
            "inventory_scan.subscriptions.discovered",
            count=len(sub_ids),
            names=[s["display_name"] for s in subscriptions],
        )

    if not sub_ids:
        log.warning("inventory_scan.empty_subscription_list")
        return {
            "subscriptions": 0, "resources": 0,
            "resource_groups": 0, "subscription_ids": [],
        }

    log.info("inventory_scan.scanning", sub_ids=sub_ids, sub_names=list(sub_map.values()))

    credential = get_credential()
    resolved_tenant_map = resolve_subscription_tenant_map(
        credential, sub_ids, sub_tenant_map
    )
    tenant_groups = group_subscriptions_by_tenant(sub_ids, resolved_tenant_map)
    log.info(
        "inventory_scan.tenant_groups",
        groups={k or "default": v for k, v in tenant_groups.items()},
    )

    total_rgs       = 0
    total_resources = 0
    batch_size      = 200
    buffer: list[dict] = []

    for tenant_id, tenant_sub_ids in tenant_groups.items():
        effective_tenant = tenant_id or None
        log.info(
            "inventory_scan.tenant.start",
            tenant=effective_tenant or "default",
            sub_ids=tenant_sub_ids,
        )

        if effective_tenant:
            rg_source = _paginate_resource_graph_tenant(
                credential, _RG_QUERY, tenant_sub_ids, effective_tenant,
                page_size=cfg.page_size,
            )
            resource_source = _paginate_resource_graph_tenant(
                credential, _RESOURCE_QUERY, tenant_sub_ids, effective_tenant,
                page_size=cfg.page_size,
            )
        else:
            rg_client = _make_resource_graph_client(None)
            rg_source = _paginate_resource_graph(
                rg_client, _RG_QUERY, tenant_sub_ids, page_size=cfg.page_size
            )
            resource_source = _paginate_resource_graph(
                rg_client, _RESOURCE_QUERY, tenant_sub_ids, page_size=cfg.page_size
            )

        log.info("inventory_scan.resource_groups.start", sub_ids=tenant_sub_ids)
        rg_buffer: list[dict] = []
        async for row in rg_source:
            props = row.get("properties") or {}
            rg_buffer.append({
                "resource_group_id":  row.get("id", ""),
                "name":               row.get("name", ""),
                "subscription_id":    row.get("subscriptionId", ""),
                "subscription_name":  sub_map.get(row.get("subscriptionId", ""), ""),
                "location":           row.get("location", ""),
                "provisioning_state": props.get("provisioningState"),
                "managed_by":         row.get("managedBy"),
                "tags":               row.get("tags"),
                "resource_count":     None,
            })

        if rg_buffer:
            async with get_session() as session:
                n = await upsert_resource_groups(session, rg_buffer)
            total_rgs += n
            log.info("inventory_scan.resource_groups.upserted", count=n, tenant=effective_tenant)
        else:
            log.warning("resource_groups.empty", subscription_ids=tenant_sub_ids)

        async for raw in resource_source:
            buffer.append(_parse_resource_row(raw, sub_map))

            if len(buffer) >= batch_size:
                async with get_session() as session:
                    n = await upsert_resources(session, buffer)
                total_resources += n
                log.info("inventory_scan.batch_saved", saved=n, total=total_resources)
                buffer.clear()

    if buffer:
        async with get_session() as session:
            n = await upsert_resources(session, buffer)
        total_resources += n
        log.info("inventory_scan.final_batch", saved=n)

    # ── 5. Back-fill resource_count on each RG row ────────────────────────────
    if total_resources > 0:
        async with get_session() as session:
            from db.sql_helpers import execute_sql, update_rg_resource_counts_sql
            await execute_sql(session, update_rg_resource_counts_sql())
        log.info("inventory_scan.resource_counts_backfilled")

    summary = {
        "subscriptions":    len(sub_ids),
        "resource_groups":  total_rgs,
        "resources":        total_resources,
        "subscription_ids": sub_ids,
    }
    log.info("inventory_scan.complete", **{k: v for k, v in summary.items() if k != "subscription_ids"})
    return summary
