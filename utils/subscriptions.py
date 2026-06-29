"""
Azure subscription discovery for web login and scanners.

Handles personal Microsoft accounts (MSA) and multi-tenant work accounts by
listing subscriptions across all accessible tenants when the default token
returns an empty set.
"""

from __future__ import annotations

from typing import Any

import httpx

from utils.logger import get_logger

log = get_logger(__name__)

# Microsoft consumer (MSA) directory — not a subscription home tenant.
MSA_CONSUMER_TENANT_ID = "9188040d-6c67-4c5e-b112-36a304b66dad"

# Subscription states we allow for scanning (portal may show "Active" for Enabled)
_SCANNABLE_SUB_STATES = frozenset({"enabled", "active", "warned", "pastdue"})


def normalize_subscription_state(state: Any) -> str:
    """Normalize SDK enum / string subscription state to a plain label."""
    if state is None:
        return "Enabled"
    if hasattr(state, "value"):
        state = state.value
    text = str(state).strip()
    if "." in text:
        text = text.rsplit(".", 1)[-1]
    return text


def is_scannable_subscription_state(state: Any) -> bool:
    return normalize_subscription_state(state).lower() in _SCANNABLE_SUB_STATES


def _username_from_access_token(access_token: str) -> str:
    import base64
    import json

    try:
        payload = access_token.split(".")[1]
        pad = "=" * (-len(payload) % 4)
        data = json.loads(base64.urlsafe_b64decode(payload + pad))
        return (
            data.get("upn")
            or data.get("unique_name")
            or data.get("preferred_username")
            or data.get("name")
            or "Azure User"
        )
    except Exception:
        return "Azure User"


def _tenant_from_access_token(access_token: str) -> str:
    import base64
    import json

    try:
        payload = access_token.split(".")[1]
        pad = "=" * (-len(payload) % 4)
        data = json.loads(base64.urlsafe_b64decode(payload + pad))
        return str(data.get("tid") or data.get("tenantId") or "")
    except Exception:
        return ""


def _list_tenant_ids(access_token: str) -> list[str]:
    """Return Azure AD tenant IDs the signed-in user can access."""
    headers = {"Authorization": f"Bearer {access_token}"}
    tenant_ids: list[str] = []
    next_url = "https://management.azure.com/tenants?api-version=2020-01-01"

    with httpx.Client(timeout=60.0) as client:
        while next_url:
            resp = client.get(next_url, headers=headers)
            resp.raise_for_status()
            payload = resp.json()
            for tenant in payload.get("value", []):
                tid = tenant.get("tenantId") or tenant.get("tenant_id")
                if tid:
                    tenant_ids.append(tid)
            next_url = payload.get("nextLink")

    return tenant_ids


def _list_subscriptions_via_rest(access_token: str, default_tenant: str = "") -> tuple[list[dict], list[str]]:
    """List subscriptions using a bearer token. Returns (subs, all_states)."""
    subs: list[dict] = []
    all_states: list[str] = []
    user_name = _username_from_access_token(access_token)
    tenant_hint = _tenant_from_access_token(access_token) or default_tenant
    headers = {"Authorization": f"Bearer {access_token}"}
    next_url = "https://management.azure.com/subscriptions?api-version=2022-12-01"

    with httpx.Client(timeout=60.0) as client:
        while next_url:
            resp = client.get(next_url, headers=headers)
            resp.raise_for_status()
            payload = resp.json()
            for sub in payload.get("value", []):
                state = normalize_subscription_state(sub.get("state"))
                all_states.append(state)
                if not is_scannable_subscription_state(state):
                    continue
                subs.append({
                    "id":          sub["subscriptionId"],
                    "name":        sub.get("displayName") or "Unknown",
                    "tenantId":    sub.get("tenantId") or tenant_hint,
                    "state":       state,
                    "user":        {"name": user_name},
                    "isDefault":   False,
                })
            next_url = payload.get("nextLink")

    return subs, all_states


def _get_subscription_tenant_rest(access_token: str, subscription_id: str) -> str:
    """Fetch the subscription home tenant via ARM (authoritative for MSA accounts)."""
    url = (
        f"https://management.azure.com/subscriptions/{subscription_id}"
        "?api-version=2022-12-01"
    )
    headers = {"Authorization": f"Bearer {access_token}"}
    with httpx.Client(timeout=60.0) as client:
        resp = client.get(url, headers=headers)
        if resp.status_code == 200:
            return str(resp.json().get("tenantId") or "")
    return ""


def _needs_tenant_resolution(tenant_id: str) -> bool:
    """True when cached tenant is missing or is the MSA consumer directory."""
    if not tenant_id:
        return True
    return tenant_id.lower() == MSA_CONSUMER_TENANT_ID.lower()


def resolve_subscription_tenant_map(
    credential,
    subscription_ids: list[str],
    existing_map: dict[str, str] | None = None,
) -> dict[str, str]:
    """
    Resolve subscription_id → home tenant_id.

    Login via SDK often attaches the MSA consumer tenant to personal subscriptions.
    ARM subscription GET returns the real home tenant required for Resource Graph.
    """
    result: dict[str, str] = {}
    existing = existing_map or {}

    for sub_id in subscription_ids:
        cached = existing.get(sub_id, "")
        if cached and not _needs_tenant_resolution(cached):
            result[sub_id] = cached
            continue

        resolved = ""
        try:
            bootstrap = credential.get_token("https://management.azure.com/.default")
            resolved = _get_subscription_tenant_rest(bootstrap.token, sub_id)
        except Exception as exc:
            log.debug("auth.sub_tenant.default_token_failed", sub_id=sub_id, error=str(exc)[:120])

        if not resolved:
            try:
                bootstrap = credential.get_token("https://management.azure.com/.default")
                for tid in _list_tenant_ids(bootstrap.token):
                    try:
                        tenant_token = credential.get_token(
                            "https://management.azure.com/.default",
                            tenant_id=tid,
                        )
                        resolved = _get_subscription_tenant_rest(tenant_token.token, sub_id)
                        if resolved:
                            break
                    except Exception:
                        continue
            except Exception as exc:
                log.debug("auth.sub_tenant.multi_tenant_failed", sub_id=sub_id, error=str(exc)[:120])

        if resolved and not _needs_tenant_resolution(resolved):
            result[sub_id] = resolved
        elif cached:
            result[sub_id] = cached

    log.info("auth.subscription_tenants.resolved", tenants=result)
    return result


def _list_subscriptions_via_sdk(credential) -> tuple[list[dict], list[str]]:
    """List subscriptions via azure-mgmt-subscription SDK."""
    from azure.mgmt.subscription import SubscriptionClient

    token = credential.get_token("https://management.azure.com/.default")
    user_name = _username_from_access_token(token.token)
    default_tenant = _tenant_from_access_token(token.token)

    subs: list[dict] = []
    all_states: list[str] = []
    client = SubscriptionClient(credential)
    for sub in client.subscriptions.list():
        state = normalize_subscription_state(sub.state)
        all_states.append(state)
        if not is_scannable_subscription_state(state):
            continue
        subs.append({
            "id":          sub.subscription_id,
            "name":        sub.display_name or "Unknown",
            "tenantId":    getattr(sub, "tenant_id", None) or default_tenant,
            "state":       state,
            "user":        {"name": user_name},
            "isDefault":   False,
        })
    return subs, all_states


def list_subscriptions_for_credential(credential) -> list[dict]:
    """
    List scannable subscriptions visible to *credential*.

    Tries SDK + default token first, then walks every accessible tenant.
    Required for personal Microsoft accounts where the first device-code token
    may target the MSA tenant and return zero subscriptions.
    """
    merged: dict[str, dict] = {}
    all_states: list[str] = []
    methods: list[str] = []

    # 1) SDK with default token
    try:
        subs, states = _list_subscriptions_via_sdk(credential)
        all_states.extend(states)
        methods.append("sdk_default")
        for sub in subs:
            merged[sub["id"]] = sub
    except Exception as exc:
        log.warning("auth.subscriptions.sdk_failed", error=str(exc)[:200])

    # 2) REST with default token
    if not merged:
        try:
            token = credential.get_token("https://management.azure.com/.default")
            subs, states = _list_subscriptions_via_rest(token.token)
            all_states.extend(states)
            methods.append("rest_default")
            for sub in subs:
                merged[sub["id"]] = sub
        except Exception as exc:
            log.warning("auth.subscriptions.rest_failed", error=str(exc)[:200])

    # 3) Multi-tenant fallback — iterate every accessible tenant
    if not merged:
        try:
            bootstrap = credential.get_token("https://management.azure.com/.default")
            tenant_ids = _list_tenant_ids(bootstrap.token)
            methods.append(f"multi_tenant({len(tenant_ids)})")
            for tid in tenant_ids:
                try:
                    tenant_token = credential.get_token(
                        "https://management.azure.com/.default",
                        tenant_id=tid,
                    )
                    subs, states = _list_subscriptions_via_rest(
                        tenant_token.token,
                        default_tenant=tid,
                    )
                    all_states.extend(states)
                    for sub in subs:
                        if not sub.get("tenantId"):
                            sub["tenantId"] = tid
                        merged[sub["id"]] = sub
                except Exception as exc:
                    log.debug(
                        "auth.subscriptions.tenant_skip",
                        tenant_id=tid,
                        error=str(exc)[:120],
                    )
        except Exception as exc:
            log.warning("auth.subscriptions.multi_tenant_failed", error=str(exc)[:200])

    result = list(merged.values())

    if result:
        tenant_map = resolve_subscription_tenant_map(
            credential,
            [s["id"] for s in result],
            {s["id"]: s.get("tenantId", "") for s in result},
        )
        for sub in result:
            if tenant_map.get(sub["id"]):
                sub["tenantId"] = tenant_map[sub["id"]]

    log.info(
        "auth.subscriptions.listed",
        scannable=len(result),
        all_states=all_states,
        methods=methods,
    )
    return result


def format_no_subscriptions_error(all_states: list[str] | None = None) -> str:
    states = sorted(set(all_states or []))
    if states:
        state_msg = f" Found subscription states: {', '.join(states)}."
    else:
        state_msg = " No subscriptions were returned by Azure for this sign-in."
    return (
        "No accessible subscriptions found for this account."
        f"{state_msg} "
        "Ensure you completed device login with the correct Azure account, "
        "have at least one Enabled subscription with Reader access, "
        "or try Service Principal login."
    )
