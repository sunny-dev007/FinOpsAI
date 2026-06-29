"""
FinOps chat — LLM model catalog (Azure deployments, Anthropic, OpenAI).

Supports multiple Azure AI Foundry deployments on one resource endpoint.
"""

from __future__ import annotations

import re
from typing import Any

from config.settings import get_settings

# Recommended Azure AI Foundry deployments (override via AZURE_OPENAI_DEPLOYMENTS).
# Include every deployment name exactly as shown in Azure AI Foundry (names must match).
DEFAULT_AZURE_DEPLOYMENTS: list[tuple[str, str]] = [
    ("gpt-4.1", "GPT-4.1"),
    ("gpt-4.1-mini", "GPT-4.1 Mini"),
    ("gpt-4o", "GPT-4o"),
    ("gpt-4o-mini", "GPT-4o Mini"),
]

# When legacy configs list both chat-main and gpt-4.1-mini, prefer the Foundry model name.
_PREFERRED_DEPLOYMENT_FOR_LABEL: dict[str, str] = {
    "gpt-4.1 mini": "gpt-4.1-mini",
}

OPENAI_PUBLIC_MODELS: list[tuple[str, str]] = [
    ("gpt-4o", "GPT-4o"),
    ("gpt-4.1", "GPT-4.1"),
    ("gpt-4.1-mini", "GPT-4.1 Mini"),
    ("gpt-4o-mini", "GPT-4o Mini"),
]

ANTHROPIC_MODELS: list[tuple[str, str]] = [
    ("claude-sonnet-4-6", "Claude Sonnet 4.6"),
]


def parse_azure_base_config(endpoint: str, fallback_model: str) -> dict[str, str]:
    """
    Normalise AZURE_OPENAI_ENDPOINT whether it is a base URL or full deployment URL.

    Works with:
      https://resource.openai.azure.com
      https://resource.cognitiveservices.azure.com/openai/deployments/gpt-4o-mini/chat/completions?api-version=...
    """
    raw = (endpoint or "").strip().rstrip("/")
    if not raw:
        return {
            "base_url": "",
            "api_version": "2024-10-21",
            "default_deployment": fallback_model or "gpt-4o-mini",
        }

    m_base = re.match(r"(https://[^/]+)", raw)
    base_url = m_base.group(1) if m_base else raw
    m_dep = re.search(r"/deployments/([^/?]+)", raw)
    m_ver = re.search(r"api-version=([^&]+)", raw)

    return {
        "base_url": base_url,
        "api_version": m_ver.group(1) if m_ver else "2024-10-21",
        "default_deployment": m_dep.group(1) if m_dep else (fallback_model or "gpt-4o-mini"),
    }


def parse_deployments_list(raw: str | None) -> list[tuple[str, str]]:
    """
    Parse AZURE_OPENAI_DEPLOYMENTS env:
      chat-main:GPT-4.1 Mini,chat-executive:GPT-4.1
    or deployment names only:
      chat-main,gpt-4o-mini
    """
    if not (raw or "").strip():
        return []

    out: list[tuple[str, str]] = []
    for part in raw.split(","):
        piece = part.strip()
        if not piece:
            continue
        if ":" in piece:
            dep, label = piece.split(":", 1)
            out.append((dep.strip(), label.strip()))
        else:
            out.append((piece, piece))
    return out


def _dedupe_deployments(items: list[tuple[str, str]]) -> list[tuple[str, str]]:
    seen: set[str] = set()
    out: list[tuple[str, str]] = []
    for dep, label in items:
        key = dep.strip()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append((key, label.strip() or key))
    return out


def resolve_azure_api_version(endpoint: str, fallback_model: str) -> str:
    """Prefer AZURE_OPENAI_API_VERSION setting over api-version embedded in a legacy full URL."""
    settings = get_settings()
    configured = (settings.azure_openai_api_version or "").strip()
    if configured:
        return configured
    return parse_azure_base_config(endpoint, fallback_model)["api_version"]


def get_azure_openai_client(deployment: str | None = None) -> tuple[Any, str, str]:
    """
    Azure OpenAI client for a specific deployment name.

    The deployment name must match Azure AI Foundry exactly (e.g. gpt-4.1, chat-executive).
    """
    settings = get_settings()
    endpoint = (settings.azure_openai_endpoint or "").strip()
    key = (settings.openai_api_key or "").strip()
    if not endpoint or not key:
        raise ValueError("Azure OpenAI is not configured (AZURE_OPENAI_ENDPOINT + OPENAI_API_KEY).")

    base = parse_azure_base_config(endpoint, settings.openai_api_model)
    api_version = resolve_azure_api_version(endpoint, settings.openai_api_model)
    use_deployment = (deployment or base["default_deployment"] or settings.openai_api_model).strip()

    from openai import AzureOpenAI

    client = AzureOpenAI(
        azure_endpoint=base["base_url"],
        api_key=key,
        api_version=api_version,
    )
    return client, use_deployment, api_version


def _disambiguate_duplicate_labels(items: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Keep every deployment; append (deployment-id) to duplicate display labels."""
    items = _dedupe_deployments(items)
    label_counts: dict[str, int] = {}
    for _, label in items:
        key = (label or "").strip().lower()
        label_counts[key] = label_counts.get(key, 0) + 1
    out: list[tuple[str, str]] = []
    for dep, label in items:
        key = (label or dep).strip().lower()
        display = label.strip() or dep
        if label_counts.get(key, 0) > 1:
            display = f"{display} ({dep})"
        out.append((dep, display))
    return out


def _dedupe_deployments_by_label(items: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """
    Legacy alias collapse: when chat-main and gpt-4.1-mini share label, keep chat-main only.
    Distinct deployment names (e.g. chat-executive vs gpt-4.1) are always kept.
    """
    items = _dedupe_deployments(items)
    by_label: dict[str, tuple[str, str]] = {}
    order: list[str] = []
    for dep, label in items:
        key = (label or dep).strip().lower()
        if key not in by_label:
            by_label[key] = (dep, label)
            order.append(key)
            continue
        preferred = _PREFERRED_DEPLOYMENT_FOR_LABEL.get(key)
        existing_dep = by_label[key][0]
        if preferred and dep == preferred:
            by_label[key] = (dep, label)
        elif preferred and existing_dep == preferred:
            continue  # drop non-preferred alias (e.g. gpt-4.1-mini when chat-main exists)
    collapsed = [by_label[k] for k in order]
    return _disambiguate_duplicate_labels(collapsed)


def _order_default_first(catalog: list[tuple[str, str]], default_dep: str) -> list[tuple[str, str]]:
    if not default_dep or not catalog:
        return catalog
    in_catalog = {d for d, _ in catalog}
    if default_dep not in catalog:
        # Default from legacy URL path may not exist on Foundry — keep catalog as-is.
        return catalog
    rest = [(d, l) for d, l in catalog if d != default_dep]
    head = next(((d, l) for d, l in catalog if d == default_dep), None)
    return [head, *rest] if head else catalog


def azure_deployment_catalog() -> list[tuple[str, str]]:
    settings = get_settings()
    endpoint = (settings.azure_openai_endpoint or "").strip()
    if not endpoint:
        return []

    base = parse_azure_base_config(endpoint, settings.openai_api_model)
    custom = parse_deployments_list(getattr(settings, "azure_openai_deployments", None))
    catalog = _dedupe_deployments(custom or list(DEFAULT_AZURE_DEPLOYMENTS))
    catalog = _dedupe_deployments_by_label(catalog)
    return _order_default_first(catalog, base["default_deployment"])


def _dedupe_model_entries(models: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Unique by id; disambiguate duplicate labels (never drop a deployment)."""
    by_id: dict[str, dict[str, Any]] = {}
    for m in models:
        by_id[m["id"]] = m
    unique = list(by_id.values())
    label_counts: dict[str, int] = {}
    for m in unique:
        label_key = f"{m.get('group')}|{(m.get('label') or '').strip().lower()}"
        label_counts[label_key] = label_counts.get(label_key, 0) + 1
    out: list[dict[str, Any]] = []
    for m in unique:
        entry = dict(m)
        label_key = f"{entry.get('group')}|{(entry.get('label') or '').strip().lower()}"
        if label_counts.get(label_key, 0) > 1:
            entry["label"] = f"{entry['label']} · {entry['model']}"
        out.append(entry)
    return out


def list_finops_models(
    *,
    azure_configured: bool,
    anthropic_configured: bool,
    openai_configured: bool,
) -> list[dict[str, Any]]:
    """Flat model list for the FinOps chat dropdown."""
    models: list[dict[str, Any]] = []

    if azure_configured:
        for dep, label in azure_deployment_catalog():
            models.append(
                {
                    "id": f"azure_openai:{dep}",
                    "provider": "azure_openai",
                    "model": dep,
                    "label": f"Azure · {label}",
                    "group": "Azure OpenAI",
                }
            )

    if anthropic_configured:
        for model_id, label in ANTHROPIC_MODELS:
            models.append(
                {
                    "id": f"anthropic:{model_id}",
                    "provider": "anthropic",
                    "model": model_id,
                    "label": f"Claude · {label}",
                    "group": "Anthropic",
                }
            )

    if openai_configured:
        for model_id, label in OPENAI_PUBLIC_MODELS:
            models.append(
                {
                    "id": f"openai:{model_id}",
                    "provider": "openai",
                    "model": model_id,
                    "label": f"OpenAI · {label}",
                    "group": "OpenAI",
                }
            )

    return _dedupe_model_entries(models)


def pick_default_model_id(models: list[dict[str, Any]] | None = None) -> str | None:
    if not models:
        return None
    ids = {m["id"] for m in models}
    for preferred in (
        "azure_openai:gpt-4.1-mini",
        "azure_openai:gpt-4o-mini",
        "azure_openai:gpt-4.1",
        "azure_openai:chat-main",
        "azure_openai:chat-executive",
        "anthropic:claude-sonnet-4-6",
        "openai:gpt-4o-mini",
    ):
        if preferred in ids:
            return preferred
    return models[0]["id"]


def resolve_model_selection(
    *,
    model_id: str | None,
    provider: str | None,
    model: str | None,
    models: list[dict[str, Any]] | None = None,
) -> tuple[str, str]:
    """Return (provider, model/deployment name) for streaming."""
    catalog = models or []
    mid = (model_id or "").strip()
    if mid:
        for entry in catalog:
            if entry["id"] == mid:
                return entry["provider"], entry["model"]

    prov = (provider or "").strip().lower()
    m = (model or "").strip()
    if prov and m:
        return prov, m
    if prov:
        for entry in catalog:
            if entry["provider"] == prov:
                return prov, entry["model"]

    default_id = pick_default_model_id(catalog)
    if default_id:
        for entry in catalog:
            if entry["id"] == default_id:
                return entry["provider"], entry["model"]

    raise ValueError("No LLM model configured")


def azure_config_summary() -> dict[str, Any]:
    """Non-secret Azure OpenAI status for the providers API."""
    settings = get_settings()
    endpoint = (settings.azure_openai_endpoint or "").strip()
    key_set = bool((settings.openai_api_key or "").strip())
    key_hint = ""
    key_val = (settings.openai_api_key or "").strip()
    if endpoint and key_val.startswith(("sk-proj", "sk-org")):
        key_hint = (
            "OPENAI_API_KEY looks like a public OpenAI key. "
            "For Azure OpenAI locally, set OPENAI_API_KEY to your Azure resource key "
            "(same value as on the live App Service)."
        )
    if not endpoint:
        return {"configured": False, "reason": "AZURE_OPENAI_ENDPOINT not set", "key_set": key_set}

    base = parse_azure_base_config(endpoint, settings.openai_api_model)
    deps = azure_deployment_catalog()
    return {
        "configured": key_set,
        "key_set": key_set,
        "base_url": base["base_url"],
        "api_version": resolve_azure_api_version(endpoint, settings.openai_api_model),
        "default_deployment": base["default_deployment"],
        "deployments": [d for d, _ in deps],
        "reason": "" if key_set else "OPENAI_API_KEY not set (Azure uses this for the API key)",
        "key_hint": key_hint,
    }


def chat_output_max_tokens(
    provider: str,
    model: str,
    requested: int,
    *,
    analytical: bool = True,
) -> int:
    """
    Model-aware output ceiling — respects client request, no forced minimums.

    Concise queries cap lower to control cost; analytical queries allow richer
    answers with charts/tables when data supports them.
    """
    m = (model or "").lower()
    req = max(int(requested or 0), 512)

    if provider == "anthropic" or "claude" in m:
        cap = 3800 if analytical else 1200
    elif any(k in m for k in ("chat-executive", "gpt-4.1")) and "mini" not in m:
        cap = 3500 if analytical else 1100
    elif any(k in m for k in ("gpt-4o", "chat-main")) and "mini" not in m:
        cap = 3200 if analytical else 1000
    elif any(k in m for k in ("mini", "gpt-4o-mini", "gpt-4.1-mini")):
        cap = 2800 if analytical else 900
    else:
        cap = 3000 if analytical else 1000

    return min(req, cap)


def chat_context_max_tokens(route_max_context: int, *, analytical: bool = True) -> int:
    """Retrieval evidence budget — lower for concise queries to save input tokens."""
    route = int(route_max_context or 0)
    if analytical:
        return min(max(route, 3200), 4500)
    return min(max(route, 1800), 2600)
