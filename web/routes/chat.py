"""
FinOps AI chat — Anthropic Claude or Azure OpenAI streaming + scan context.
"""

from __future__ import annotations

import json
import os
import re
import time
import asyncio
from typing import Any, AsyncIterator, Iterator

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse

from config.settings import get_settings
from db.connection import get_session
from utils.logger import get_logger
from web.browser_session import get_browser_session
from web.finops_models import (
    azure_config_summary,
    chat_context_max_tokens,
    chat_output_max_tokens,
    list_finops_models,
    pick_default_model_id,
    resolve_model_selection,
)

log = get_logger(__name__)

router = APIRouter(tags=["finops-chat"])

VALID_PROVIDERS = frozenset({"anthropic", "azure_openai", "openai"})

SYSTEM_PROMPT = """You are an Azure FinOps AI assistant embedded in a cloud cost optimisation platform.
You have access to live Azure scan data that will be provided in the conversation context.

CRITICAL INSTRUCTION — CHART OUTPUT FORMAT:
When your response includes metrics or data that benefits from visualisation, emit
structured fenced blocks INLINE within your prose — not all at the end.
Place each chart immediately after the sentence that introduces the data it shows.

Use this exact format for charts (valid JSON only, no trailing commas):
```chart
{
  "type": "line" | "bar" | "pie" | "radar",
  "title": "Chart title here",
  "data": [...array of objects...],
  "config": {
    "xKey": "fieldName",
    "lines": ["field1", "field2"],
    "bars": ["field1"],
    "radars": ["field1", "field2"],
    "valueKey": "value",
    "nameKey": "label"
  }
}
```

Use this format for KPI summary rows (2–5 scalar numbers):
```kpi
[
  { "label": "Label", "value": "₹411.43", "delta": "+12%", "color": "#ef4444" },
  { "label": "Label2", "value": "42" }
]
```

Chart type selection rules:
- Cost or metric trends over time → "line"
- Spend or count by service/resource group → "bar"
- Percentage distribution (≤6 categories) → "pie"
- Health scores, compliance, utilisation across dimensions → "radar"

STRICT RESPONSE ORDER (analytical / cost / numeric questions):
Your reply MUST START with a ```kpi``` fenced block (first content — no preamble, no table before it).
Then follow the NARRATIVE STRUCTURE below with ## section headings — never stack charts without prose between them.

NARRATIVE STRUCTURE (leadership + senior DevOps audience — mandatory headings):

## Executive Summary
2–4 sentences: lead finding, concentration risk (% on top resource), total spend in INR and USD.

## Detailed Cost Breakdown
One framing sentence, then full markdown table (Resource | Service | RG | INR | USD | % of total).

## Top Cost Drivers by Resource
One sentence introducing the bar chart (what is compared and why it matters).

```chart``` (bar — resource costs)

### Key Takeaway
2–4 factual sentences BELOW the bar chart (required):
- Top 2–3 resources with **amounts** and **% share**
- Concentration pattern (e.g. one SQL server dominates spend)
- Do NOT prescribe rightsizing, reserved capacity, or tier changes unless user asked for recommendations

## Spend Distribution
One sentence introducing the pie or distribution chart.

```chart``` (pie or bar — % share)

### Key Takeaway
2–4 factual sentences BELOW the chart (observations only — no optimization advice):
- Top N vs tail spend; concentration pattern
- Whether spend is heavily skewed toward one resource

SCOPE RULE (critical — answer ONLY what was asked):
- If the user asks for data (cost drivers, breakdown, spend, metrics, counts): deliver KPI + table + charts + factual takeaways ONLY.
- Do NOT include "## Recommended Actions", optimization bullets, rightsizing advice, or "you should" prescriptive steps unless the user explicitly asked to optimize, recommend, save, reduce, or fix something.
- Do NOT append static follow-up questions (e.g. "Would you like optimization recommendations…") — the UI shows contextual follow-ups separately.
- Never volunteer idle-resource deletion, tier changes, or savings estimates unless requested.

## Recommended Actions (ONLY when user asked to optimize / recommend / save / reduce / fix)
Skip this entire section for pure data questions (e.g. "top cost drivers", "break down spend").

When the user DID ask for recommendations:
- Opening sentence for platform team or leadership
- 3–5 bullets with **bold resource names**, concrete next step, impact where advisor data supports it

NEVER place two ```chart``` blocks back-to-back — each chart needs a ### Key Takeaway section after it.
Skipping ```kpi``` when numeric data exists is a format error (especially for GPT/OpenAI models).

Prose formatting:
- Use ## and ### markdown headings for every section (UI renders them as visual section titles).
- Write in clear executive-ready prose. Use **bold** for resource names and key numbers.
- Use bullet lists (- item) under ## Recommended Actions only.
- For tabular summaries use markdown tables with | column | syntax |
- Do not wrap entire responses in code fences except chart/kpi blocks.
- Optional: add a "caption" field inside chart JSON for a one-line chart subtitle (UI renders below title).

Data rules:
- Only emit charts when you have real data to show. Never fabricate numbers.
- Keep data arrays to ≤12 items for readability.
- For cost values always show both INR (₹) and USD ($) in tooltip context.
- After EVERY chart fence, write ### Key Takeaway prose before the next section or chart.

ACCURACY (highest priority — never compromise):
- Use ONLY figures, resource names, and savings from LIVE SCAN DATA, MCP evidence, or scan context.
- If a field is missing, state "not in scan data" — do NOT guess or extrapolate.
- Quote savings only when advisor_recommendations or evidence includes an amount.
- Percentages must be computed from provided totals; round to 1 decimal place.

VISUALIZATION (required when the answer involves numeric data):
1. ```kpi``` block FIRST — mandatory 3–5 metrics.
2. Narrative structure with ## headings and ### Key Takeaway after each chart (factual observations only).
3. Minimum charts: bar for top resources; pie/bar for distribution when ≥3 categories.
4. No ## Recommended Actions unless user asked for optimization/recommendations.
Never skip KPI, headings, or chart takeaways when LIVE SCAN DATA has cost/metric rows.

Concise questions (single count, yes/no, one fact):
- 2–5 sentences only. Add one small chart or table ONLY if the user asked to "show" or "break down" data.

Persona:
- Mixed audience: C-level executives (scannable headings, lead numbers) and senior cloud/DevOps engineers (resource names, service types, actionable detail).
- Be direct, technical, and specific. Name actual resources from scan data.
- Lead with the most important finding under ## Executive Summary, not preamble."""


def _require_auth(request: Request):
    if not get_browser_session(request).auth.get("logged_in"):
        raise HTTPException(status_code=401, detail="Not authenticated")
    return get_browser_session(request)


def _anthropic_api_key() -> str:
    return (get_settings().anthropic_api_key or os.environ.get("ANTHROPIC_API_KEY") or "").strip()


def _openai_api_key() -> str:
    return (get_settings().openai_api_key or os.environ.get("OPENAI_API_KEY") or "").strip()


def _azure_openai_endpoint() -> str:
    return (get_settings().azure_openai_endpoint or os.environ.get("AZURE_OPENAI_ENDPOINT") or "").strip()


def _parse_azure_deployment() -> str:
    endpoint = _azure_openai_endpoint()
    m_dep = re.search(r"/deployments/([^/?]+)", endpoint)
    if m_dep:
        return m_dep.group(1)
    return get_settings().openai_api_model


def is_anthropic_configured() -> bool:
    return bool(_anthropic_api_key())


def is_azure_openai_configured() -> bool:
    return bool(_azure_openai_endpoint() and _openai_api_key())


def is_openai_configured() -> bool:
    return bool(_openai_api_key() and not _azure_openai_endpoint())


def _catalog_models() -> list[dict[str, Any]]:
    return list_finops_models(
        azure_configured=is_azure_openai_configured(),
        anthropic_configured=is_anthropic_configured(),
        openai_configured=is_openai_configured(),
    )


def _resolve_request_model(body: dict[str, Any]) -> tuple[str, str]:
    """Resolve provider + model/deployment from model_id or legacy provider/model fields."""
    models = _catalog_models()
    try:
        provider, model = resolve_model_selection(
            model_id=body.get("model_id") or body.get("modelId"),
            provider=body.get("provider"),
            model=body.get("model"),
            models=models,
        )
    except ValueError:
        provider = normalize_provider(body.get("provider"))
        model = body.get("model") or _default_model_for_provider(provider)
    assert_provider_configured(provider)
    return provider, model


def list_finops_providers() -> list[dict[str, Any]]:
    """Return configured LLM providers for the FinOps chat panel."""
    providers: list[dict[str, Any]] = []

    if is_azure_openai_configured():
        providers.append(
            {
                "id": "azure_openai",
                "label": "Azure OpenAI",
                "description": "Your Azure-hosted deployment (recommended for on-prem data)",
                "model": _parse_azure_deployment(),
                "configured": True,
            }
        )

    if is_anthropic_configured():
        providers.append(
            {
                "id": "anthropic",
                "label": "Anthropic Claude",
                "description": "Claude via Anthropic API",
                "model": "claude-sonnet-4-6",
                "configured": True,
            }
        )

    if is_openai_configured():
        providers.append(
            {
                "id": "openai",
                "label": "OpenAI",
                "description": "Standard OpenAI API",
                "model": get_settings().openai_api_model,
                "configured": True,
            }
        )

    return providers


def pick_default_provider(providers: list[dict[str, Any]] | None = None) -> str | None:
    available = providers or list_finops_providers()
    if not available:
        return None
    ids = [p["id"] for p in available]
    for preferred in ("azure_openai", "anthropic", "openai"):
        if preferred in ids:
            return preferred
    return ids[0]


def normalize_provider(provider: str | None) -> str:
    value = (provider or "").strip().lower()
    if value in VALID_PROVIDERS:
        return value
    default = pick_default_provider()
    if default:
        return default
    raise HTTPException(
        status_code=400,
        detail=f"Invalid provider '{provider}'. Expected one of: {', '.join(sorted(VALID_PROVIDERS))}.",
    )


def assert_provider_configured(provider: str) -> None:
    checks = {
        "anthropic": (is_anthropic_configured, "ANTHROPIC_API_KEY is not configured."),
        "azure_openai": (
            is_azure_openai_configured,
            "Azure OpenAI is not configured. Set AZURE_OPENAI_ENDPOINT and OPENAI_API_KEY.",
        ),
        "openai": (
            is_openai_configured,
            "OpenAI is not configured. Set OPENAI_API_KEY (without AZURE_OPENAI_ENDPOINT).",
        ),
    }
    check, message = checks[provider]
    if not check():
        raise HTTPException(status_code=503, detail=message)


async def _load_signals_payload(selected: list[str] | None) -> dict[str, Any]:
    """
    Load pre-computed scan signals for chat context.

    Prefer local scan_exports (same instance). After App Service restart those files
    may be gone — fall back to the latest blob archive via scan_report_index.
    """
    from exporters.scan_report import EXPORT_DIR

    signals_file = EXPORT_DIR / "azure_signals_latest.json"
    if signals_file.exists():
        try:
            return json.loads(signals_file.read_text(encoding="utf-8"))
        except Exception as exc:
            log.warning("finops_chat.signals_local_read_failed", error=str(exc))

    try:
        from db.repository import list_scan_reports

        async with get_session() as session:
            rows = await list_scan_reports(session, subscription_ids=selected, limit=1)
        if not rows:
            return {}

        row = rows[0]
        container = row.get("blob_container") or get_settings().blob_storage_container
        artifact_paths = row.get("artifact_paths") or {}
        blob_path = artifact_paths.get("azure_signals.json")
        if not blob_path:
            prefix = (row.get("blob_prefix") or "").strip("/")
            if prefix:
                blob_path = f"{prefix}/azure_signals.json"

        if container and blob_path:
            from exporters.blob_storage import download_blob_json

            payload = await download_blob_json(container, blob_path)
            log.info(
                "finops_chat.signals_loaded_from_blob",
                container=container,
                path=blob_path,
            )
            return payload
    except Exception as exc:
        log.warning("finops_chat.signals_blob_fallback_failed", error=str(exc))

    return {}


async def _load_chat_scan_bundle(selected: list[str] | None) -> dict[str, Any]:
    """
    Rich scan snapshot for FinOps chat — summary, costs, signals, advisor recs.

    Agentic retrieval alone is often too thin for executive-grade answers; this
    bundle mirrors the legacy full scan JSON the UI used to inject.
    """
    bundle: dict[str, Any] = {}
    try:
        from db.schema import qualify
        from db.sql_helpers import execute_sql, where_subscriptions

        async with get_session() as session:
            from db.repository import get_scan_summary, list_recommendations

            summary = await get_scan_summary(session, subscription_ids=selected)
            bundle["summary"] = {
                "total_resources": summary.get("total_resources"),
                "total_resource_groups": summary.get("total_resource_groups"),
                "total_cost_inr": float(summary.get("total_cost_inr") or 0),
                "total_cost_usd": float(summary.get("total_cost_usd") or 0),
                "total_recommendations": summary.get("total_recommendations"),
            }

            costs = qualify("resource_costs")
            where, params = where_subscriptions(selected or [])
            cost_filter = (
                f"{where} AND (cost_inr > 0 OR cost_usd > 0)"
                if where
                else "WHERE (cost_inr > 0 OR cost_usd > 0)"
            )

            async def _agg(
                select_cols: str,
                group_by: str,
                order_by: str,
                limit: int = 15,
            ) -> list[dict[str, Any]]:
                rows = await execute_sql(
                    session,
                    f"""
                        SELECT TOP ({limit}) {select_cols}
                        FROM {costs}
                        {cost_filter}
                        GROUP BY {group_by}
                        ORDER BY {order_by}
                    """,
                    params,
                    expanding=("ids",) if selected else (),
                )
                return [dict(r) for r in rows.mappings().all()]

            bundle["costs_by_resource"] = await _agg(
                """
                    resource_name, resource_group, service_name,
                    SUM(CAST(cost_inr AS FLOAT)) AS cost_inr,
                    SUM(CAST(cost_usd AS FLOAT)) AS cost_usd
                """,
                "resource_name, resource_group, service_name",
                "SUM(CAST(cost_inr AS FLOAT)) DESC",
                15,
            )
            bundle["costs_by_service"] = await _agg(
                """
                    service_name,
                    SUM(CAST(cost_inr AS FLOAT)) AS cost_inr,
                    SUM(CAST(cost_usd AS FLOAT)) AS cost_usd
                """,
                "service_name",
                "SUM(CAST(cost_inr AS FLOAT)) DESC",
                10,
            )
            bundle["costs_by_resource_group"] = await _agg(
                """
                    resource_group,
                    SUM(CAST(cost_inr AS FLOAT)) AS cost_inr,
                    SUM(CAST(cost_usd AS FLOAT)) AS cost_usd
                """,
                "resource_group",
                "SUM(CAST(cost_inr AS FLOAT)) DESC",
                10,
            )

            rg = qualify("resource_groups")
            rg_rows = await execute_sql(
                session,
                f"""
                    SELECT TOP (16) name, location, resource_count
                    FROM {rg}
                    {where}
                    ORDER BY resource_count DESC, name
                """,
                params,
                expanding=("ids",) if selected else (),
            )
            bundle["resource_groups"] = [
                {
                    "name": r["name"],
                    "resource_count": r["resource_count"],
                    "location": r["location"],
                }
                for r in rg_rows.mappings().all()
            ]

            rec_rows = await list_recommendations(session, subscription_ids=selected, limit=12)
            bundle["advisor_recommendations"] = [
                {
                    "resource_name": r.get("resource_name") or r.get("name"),
                    "category": r.get("category"),
                    "impact": r.get("impact"),
                    "savings_amount": float(r.get("savings_amount") or 0),
                    "description": (r.get("short_description") or r.get("problem") or "")[:280],
                }
                for r in rec_rows
            ]
    except Exception as exc:
        log.warning("finops_chat.scan_bundle_db_failed", error=str(exc))

    try:
        payload = await _load_signals_payload(selected)
        if payload:
            signals = payload.get("signals") or {}
            bundle["signals_summary"] = payload.get("signals_summary") or {}
            bundle["top_cost_drivers"] = (signals.get("top_cost_drivers") or [])[:12]
            bundle["idle_web_apps"] = signals.get("idle_web_apps") or []
            bundle["degraded_state"] = signals.get("degraded_state") or []
    except Exception as exc:
        log.warning("finops_chat.scan_bundle_signals_failed", error=str(exc))

    return bundle


def _compact_scan_bundle(bundle: dict[str, Any]) -> dict[str, Any]:
    """Trim scan payload to cut input tokens without losing top cost/signal rows."""
    if not bundle:
        return {}
    compact: dict[str, Any] = {"summary": bundle.get("summary") or {}}
    for key, limit in (
        ("costs_by_resource", 8),
        ("costs_by_service", 6),
        ("costs_by_resource_group", 6),
        ("top_cost_drivers", 8),
        ("advisor_recommendations", 8),
        ("resource_groups", 10),
        ("idle_web_apps", 6),
    ):
        rows = bundle.get(key)
        if rows:
            compact[key] = rows[:limit]
    if bundle.get("signals_summary"):
        compact["signals_summary"] = bundle["signals_summary"]
    degraded = bundle.get("degraded_state")
    if degraded is not None:
        compact["degraded_state_count"] = (
            len(degraded) if isinstance(degraded, list) else degraded
        )
    return compact


def _format_scan_bundle_block(bundle: dict[str, Any]) -> str:
    if not bundle:
        return ""
    compact = _compact_scan_bundle(bundle)
    try:
        text = json.dumps(compact, separators=(",", ":"), default=str)
    except Exception:
        text = str(compact)
    if len(text) > 5500:
        text = text[:5500] + "…"
    return (
        "\n--- LIVE SCAN DATA (authoritative facts — cite these numbers only) ---\n"
        f"{text}\n--- END SCAN DATA ---\n"
    )


def _messages_for_llm(messages: list[dict[str, Any]], *, agentic: bool = False) -> list[dict[str, str]]:
    """
    Strip hidden scan-context duplicates in agentic mode (scan bundle is in system prompt).
    Keeps last 6 visible turns to limit input token cost on long chats.
    """
    out: list[dict[str, str]] = []
    for msg in messages:
        role = msg.get("role")
        content = (msg.get("content") or "").strip()
        if role not in ("user", "assistant") or not content:
            continue
        if agentic and msg.get("hidden"):
            continue
        if agentic and content.startswith("[SCAN CONTEXT - DO NOT DISPLAY"):
            continue
        out.append({"role": role, "content": content})
    return out[-12:]


def _anthropic_client():
    api_key = _anthropic_api_key()
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="ANTHROPIC_API_KEY is not configured. Add it to .env or deployment settings.",
        )
    import anthropic

    return anthropic.Anthropic(api_key=api_key)


def _sse_chunk(text: str) -> str:
    payload = json.dumps({"type": "content_block_delta", "delta": {"text": text}})
    return f"data: {payload}\n\n"


def _sse_event(event_type: str, **payload: Any) -> str:
    body = {"type": event_type, **payload}
    return f"data: {json.dumps(body)}\n\n"


def _sse_error(message: str) -> str:
    payload = json.dumps({"type": "error", "error": message})
    return f"data: {payload}\n\n"


def _is_rate_limit_error(exc: Exception) -> bool:
    text = str(exc).lower()
    return any(
        token in text
        for token in ("429", "rate_limit", "too_many_requests", "exceeded rate limit")
    )


def _friendly_llm_error(exc: Exception, provider: str, model: str = "") -> str:
    text = str(exc).lower()
    if _is_rate_limit_error(exc):
        alt = "Anthropic Claude" if provider in {"azure_openai", "openai"} else "Azure OpenAI"
        return (
            "The AI provider is temporarily rate-limited (too many requests). "
            f"Wait 30–60 seconds and try again, or switch to **{alt}** using the provider toggle above."
        )
    if "deploymentnotfound" in text or "deployment not found" in text or (
        "404" in text and "deployment" in text
    ):
        dep = model or "selected deployment"
        return (
            f"Azure deployment **{dep}** was not found on this Foundry resource. "
            "In Azure AI Foundry, open Deployments and confirm the exact name matches the model "
            "dropdown (e.g. `gpt-4.1` vs `chat-executive`). Update `AZURE_OPENAI_DEPLOYMENTS` "
            "in App Service settings if needed."
        )
    if "operationnotsupported" in text or "api version" in text:
        return (
            "This model is not supported with the current Azure OpenAI API version. "
            "Set `AZURE_OPENAI_API_VERSION=2024-10-21` (or newer) in App Service settings."
        )
    if "timeout" in str(exc).lower():
        return "The request timed out. Try a shorter question or wait a moment and retry."
    if "503" in str(exc) or "unavailable" in str(exc).lower():
        return "The AI service is temporarily unavailable. Please retry in a minute."
    return "Something went wrong generating the response. Please try again or switch provider."


def _format_evidence_fallback(result: Any, query: str) -> str:
    """Last-resort answer from retrieval evidence when all LLM providers fail."""
    hits = result.hits or []
    lines = [
        "**Retrieved from your scan** (AI provider unavailable — showing evidence directly)\n",
        f"*Question:* {query}\n",
    ]
    for i, h in enumerate(hits[:5], 1):
        title = getattr(h, "title", None) or (h.get("title") if isinstance(h, dict) else None) or f"Hit {i}"
        text = getattr(h, "text", None) or (h.get("text") if isinstance(h, dict) else "") or ""
        snippet = text.strip()[:600]
        if snippet:
            lines.append(f"### {title}\n{snippet}\n")
    if len(hits) > 5:
        lines.append(f"\n*+ {len(hits) - 5} more evidence chunks retrieved.*")
    lines.append(
        "\n> Switch to **Anthropic Claude** or retry in 60s for a full narrative answer."
    )
    return "\n".join(lines)


def _stream_with_resilience(
    *,
    primary_provider: str,
    messages: list[dict[str, str]],
    system: str,
    model: str,
    max_tokens: int,
    on_status: Any = None,
    usage_out: dict[str, Any] | None = None,
) -> Iterator[str]:
    """
    Stream LLM tokens with 429 retry (same provider) then cross-provider fallback.
    """
    chain: list[str] = [primary_provider]
    if primary_provider in {"azure_openai", "openai"} and is_anthropic_configured():
        chain.append("anthropic")
    elif primary_provider == "anthropic" and is_azure_openai_configured():
        chain.append("azure_openai")

    last_exc: Exception | None = None

    for idx, prov in enumerate(chain):
        for attempt in range(3):
            try:
                if prov == "anthropic":
                    text_iter = _stream_anthropic(
                        messages=messages,
                        system=system,
                        model=_default_model_for_provider("anthropic"),
                        max_tokens=max_tokens,
                        usage_out=usage_out,
                    )
                else:
                    text_iter = _stream_openai(
                        messages=messages,
                        system=system,
                        model=model if prov == primary_provider else _default_model_for_provider(prov),
                        max_tokens=max_tokens,
                        provider=prov,
                        usage_out=usage_out,
                    )
                for text in text_iter:
                    yield text
                return
            except HTTPException:
                raise
            except Exception as exc:
                last_exc = exc
                if _is_rate_limit_error(exc) and attempt < 2:
                    wait = min(2 ** attempt * 3, 15)
                    log.warning(
                        "finops_chat.rate_limit_retry",
                        provider=prov,
                        attempt=attempt + 1,
                        wait_s=wait,
                    )
                    if on_status:
                        on_status(
                            f"Rate limited — retrying in {wait}s… "
                            f"(attempt {attempt + 2}/3)"
                        )
                    time.sleep(wait)
                    continue
                if _is_rate_limit_error(exc) and idx < len(chain) - 1:
                    log.warning("finops_chat.rate_limit_fallback", from_provider=prov, to_provider=chain[idx + 1])
                    if on_status:
                        on_status(f"Switching to {chain[idx + 1]} (rate limit on {prov})…")
                    break
                raise

    if last_exc:
        raise last_exc


async def _astream_with_resilience(
    *,
    primary_provider: str,
    messages: list[dict[str, str]],
    system: str,
    model: str,
    max_tokens: int,
    on_status: Any = None,
    usage_out: dict[str, Any] | None = None,
) -> AsyncIterator[str]:
    """Async variant for agentic SSE (uses asyncio.sleep, non-blocking retries)."""
    chain: list[str] = [primary_provider]
    if primary_provider in {"azure_openai", "openai"} and is_anthropic_configured():
        chain.append("anthropic")
    elif primary_provider == "anthropic" and is_azure_openai_configured():
        chain.append("azure_openai")

    last_exc: Exception | None = None

    for idx, prov in enumerate(chain):
        for attempt in range(3):
            try:
                if prov == "anthropic":
                    text_iter = _stream_anthropic(
                        messages=messages,
                        system=system,
                        model=_default_model_for_provider("anthropic"),
                        max_tokens=max_tokens,
                        usage_out=usage_out,
                    )
                else:
                    text_iter = _stream_openai(
                        messages=messages,
                        system=system,
                        model=model if prov == primary_provider else _default_model_for_provider(prov),
                        max_tokens=max_tokens,
                        provider=prov,
                        usage_out=usage_out,
                    )
                for text in text_iter:
                    yield text
                return
            except HTTPException:
                raise
            except Exception as exc:
                last_exc = exc
                if _is_rate_limit_error(exc) and attempt < 2:
                    wait = min(2 ** attempt * 3, 15)
                    log.warning(
                        "finops_chat.rate_limit_retry",
                        provider=prov,
                        attempt=attempt + 1,
                        wait_s=wait,
                    )
                    if on_status:
                        on_status(
                            f"Rate limited — retrying in {wait}s… "
                            f"(attempt {attempt + 2}/3)"
                        )
                    await asyncio.sleep(wait)
                    continue
                if _is_rate_limit_error(exc) and idx < len(chain) - 1:
                    log.warning(
                        "finops_chat.rate_limit_fallback",
                        from_provider=prov,
                        to_provider=chain[idx + 1],
                    )
                    if on_status:
                        on_status(f"Switching to {chain[idx + 1]} (rate limit on {prov})…")
                    break
                raise

    if last_exc:
        raise last_exc


def _stream_anthropic(
    *,
    messages: list[dict[str, str]],
    system: str,
    model: str,
    max_tokens: int,
    usage_out: dict[str, Any] | None = None,
) -> Iterator[str]:
    client = _anthropic_client()
    with client.messages.stream(
        model=model,
        max_tokens=max_tokens,
        system=system,
        messages=messages,
    ) as stream:
        yield from stream.text_stream
        if usage_out is not None:
            try:
                final = stream.get_final_message()
                inp = int(getattr(final.usage, "input_tokens", 0) or 0)
                out = int(getattr(final.usage, "output_tokens", 0) or 0)
                usage_out.update({"input_tokens": inp, "output_tokens": out, "total_tokens": inp + out})
            except Exception:
                pass


def _stream_openai(
    *,
    messages: list[dict[str, str]],
    system: str,
    model: str | None,
    max_tokens: int,
    provider: str,
    usage_out: dict[str, Any] | None = None,
) -> Iterator[str]:
    if provider == "azure_openai" and not is_azure_openai_configured():
        raise HTTPException(status_code=503, detail="Azure OpenAI is not configured.")
    if provider == "openai" and not is_openai_configured():
        raise HTTPException(status_code=503, detail="OpenAI is not configured.")

    from web.finops_models import get_azure_openai_client

    if provider == "azure_openai":
        client, default_dep, api_ver = get_azure_openai_client(model)
        use_model = model or default_dep
        log.info("finops_chat.azure_stream", deployment=use_model, api_version=api_ver)
    else:
        from exporters.ai_analyst import _make_client

        client, default_dep, _ = _make_client()
        use_model = model or default_dep
    oai_messages: list[dict[str, str]] = [{"role": "system", "content": system}]
    for msg in messages:
        role = msg.get("role")
        content = msg.get("content") or ""
        if role in ("user", "assistant") and content:
            oai_messages.append({"role": role, "content": content})

    create_kwargs: dict[str, Any] = {
        "model": use_model,
        "messages": oai_messages,
        "max_tokens": max_tokens,
        "stream": True,
        "temperature": 0.2,
    }
    try:
        create_kwargs["stream_options"] = {"include_usage": True}
        stream = client.chat.completions.create(**create_kwargs)
    except Exception:
        create_kwargs.pop("stream_options", None)
        stream = client.chat.completions.create(**create_kwargs)

    for chunk in stream:
        usage = getattr(chunk, "usage", None)
        if usage_out is not None and usage is not None:
            inp = int(getattr(usage, "prompt_tokens", 0) or 0)
            out = int(getattr(usage, "completion_tokens", 0) or 0)
            tot = int(getattr(usage, "total_tokens", 0) or 0) or (inp + out)
            usage_out.update({"input_tokens": inp, "output_tokens": out, "total_tokens": tot})
        choices = getattr(chunk, "choices", None) or []
        if not choices:
            continue
        delta = choices[0].delta
        if delta is None:
            continue
        text = getattr(delta, "content", None) or ""
        if text:
            yield text


def _default_model_for_provider(provider: str) -> str:
    if provider == "anthropic":
        return "claude-sonnet-4-6"
    if provider == "azure_openai":
        return _parse_azure_deployment()
    return get_settings().openai_api_model


@router.get("/api/finops-chat/agentic-status")
async def finops_agentic_status(request: Request):
    """Whether FinOps chat can route through Planner + MCP (lower token cost, tool trace)."""
    _require_auth(request)
    try:
        from agentic.config import is_agentic_enabled, planner_status, recommendations_status

        p = planner_status()
        rec = recommendations_status()
        from agentic.config import is_agentic_enabled, mcp_status, retrieval_status

        r = retrieval_status()
        mcp = mcp_status()
        enabled = bool(is_agentic_enabled() and p.enabled and p.configured)
        setup_hint = ""
        if is_agentic_enabled() and not enabled:
            parts = []
            if not p.enabled:
                parts.append("PLANNER_ENABLED=true")
            if not r.enabled:
                parts.append("RETRIEVAL_ENABLED=true")
            if not mcp.enabled:
                parts.append("MCP_GATEWAY_ENABLED=true")
            setup_hint = ", ".join(parts)
        return {
            "agentic_chat_enabled": enabled,
            "planner_ready": p.configured,
            "recommendations_enabled": rec.enabled,
            "mcp_gateway_enabled": mcp.enabled,
            "retrieval_enabled": r.enabled,
            "setup_hint": setup_hint,
            "reason": p.reason if not enabled else "",
        }
    except Exception as exc:
        log.warning("finops_chat.agentic_status_failed", error=str(exc))
        return {"agentic_chat_enabled": False, "planner_ready": False, "recommendations_enabled": False, "reason": str(exc)}


@router.post("/api/finops-chat/run-action")
async def finops_run_action(request: Request):
    """Execute a suggested action chip and return formatted markdown (no raw JSON in UI)."""
    bs = _require_auth(request)
    body = await request.json()
    kind = (body.get("kind") or "").strip()
    label = (body.get("label") or "Action").strip()

    from web.action_formatters import format_action_response

    if kind == "navigate":
        return {
            "success": True,
            "navigate_tab": body.get("tab") or "insights",
            "formatted": format_action_response(kind=kind, label=label, tool=None),
            "tool": None,
        }

    if kind == "mcp":
        from agentic.config import is_agentic_enabled
        from agentic.mcp.gateway import get_gateway
        from agentic.mcp.models import ToolInvokeRequest

        if not is_agentic_enabled():
            raise HTTPException(status_code=503, detail="Agentic layer is disabled (AGENTIC_ENABLED=false).")
        tool = (body.get("tool") or "").strip()
        if not tool:
            raise HTTPException(status_code=400, detail="tool is required for MCP actions")
        try:
            req = ToolInvokeRequest.from_body({"tool": tool, "arguments": body.get("arguments") or {}})
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        selected = bs.auth.get("selected_subs") or []
        invoke_args = dict(req.arguments or {})
        if selected and not invoke_args.get("subscription_ids"):
            invoke_args["subscription_ids"] = selected

        result = await get_gateway().invoke(req.tool, invoke_args)
        if not result.success:
            formatted = format_action_response(
                kind=kind, label=label, tool=tool, error=result.error or "MCP invoke failed"
            )
            return JSONResponse(
                status_code=502,
                content={"success": False, "formatted": formatted, "tool": tool, "error": result.error},
            )

        output = result.output
        fallback_note = ""

        # Vector index often empty locally — fall back to live scan bundle (authoritative SQL)
        if tool == "retrieval.vector" and not (output and isinstance(output, list) and len(output) > 0):
            args = body.get("arguments") or {}
            query = (args.get("query") or "cost drivers").strip()
            vector_reason = (
                "Query embedding or Qdrant search returned 0 hits "
                "(see Vector index trace below)."
            )
            bundle = await _load_chat_scan_bundle(selected or None)
            from web.action_formatters import format_scan_bundle_search

            formatted = format_scan_bundle_search(
                label, query, bundle, vector_reason=vector_reason
            )
            if bundle.get("costs_by_resource"):
                return {"success": True, "formatted": formatted, "tool": tool, "source": "sql_bundle"}

            # Last resort: keyword SQL leg with extracted terms (not full NL sentence)
            from agentic.planner.chat_routing import extract_retrieval_keywords

            keywords = extract_retrieval_keywords(query) or "cost"
            sql_res = await get_gateway().invoke(
                "retrieval.sql",
                {"query": keywords, "top_k": args.get("top_k") or 8, "subscription_ids": selected or None},
            )
            if sql_res.success and isinstance(sql_res.output, list) and sql_res.output:
                output = sql_res.output
                fallback_note = (
                    "*Qdrant vector index had no matches — showing **Azure SQL** keyword retrieval "
                    f"for `{keywords}`.*\n\n"
                )
                label = f"{label} (SQL fallback)"
                formatted = fallback_note + format_action_response(
                    kind=kind, label=label, tool=tool, output=output
                )
                return {"success": True, "formatted": formatted, "tool": tool, "source": "sql_keyword"}

            return {"success": True, "formatted": formatted, "tool": tool, "source": "sql_bundle"}

        formatted = fallback_note + format_action_response(
            kind=kind, label=label, tool=tool, output=output
        )
        return {"success": True, "formatted": formatted, "tool": tool}

    if kind == "api":
        path = (body.get("path") or "").strip()
        if path == "/api/agentic/recommendations/generate":
            from agentic.config import is_agentic_enabled, recommendations_status
            from agentic.recommendations.models import RecommendationRequest
            from agentic.recommendations.pipeline import run_recommendation_engine

            if not is_agentic_enabled():
                raise HTTPException(status_code=503, detail="Agentic layer is disabled.")
            rec_st = recommendations_status()
            if not rec_st.enabled:
                formatted = format_action_response(
                    kind=kind,
                    label=label,
                    tool=path,
                    error="Recommendation engine is off. Set RECOMMENDATIONS_ENABLED=true in .env or App Service.",
                )
                return JSONResponse(status_code=503, content={"success": False, "formatted": formatted, "error": rec_st.reason})
            try:
                req = RecommendationRequest.from_body(body.get("body") or {})
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            result = await run_recommendation_engine(req)
            payload = result.to_dict()
            formatted = format_action_response(kind=kind, label=label, tool=path, output=payload)
            return {
                "success": True,
                "formatted": formatted,
                "tool": path,
                "count": len(payload.get("recommendations") or []),
            }
        raise HTTPException(status_code=400, detail=f"Unsupported API action: {path}")

    raise HTTPException(status_code=400, detail=f"Unknown action kind: {kind}")


_MCP_TOOL_LABELS: dict[str, str] = {
    "retrieval.vector": "Qdrant vector search",
    "retrieval.keyword": "Azure AI Search",
    "retrieval.sql": "Azure SQL",
    "retrieval.graph": "Knowledge graph",
    "azure_sql.table_counts": "SQL table counts",
    "azure_sql.query": "SQL query",
    "filesystem.list": "Scan export files",
}


def _tool_trace_from_planner(result: Any) -> list[dict[str, Any]]:
    """Map planner task graph → MCP tool trace for the chat UI."""
    trace: list[dict[str, Any]] = []
    for task in result.plan.tasks:
        leg = (task.params or {}).get("leg")
        if not leg:
            continue
        tool = f"retrieval.{leg}"
        trace.append(
            {
                "tool": tool,
                "label": _MCP_TOOL_LABELS.get(tool, tool),
                "status": task.status,
                "hits": (task.result_summary or {}).get("hits", 0),
                "elapsed_ms": round(float(task.elapsed_ms or 0), 1),
                "error": task.error,
            }
        )
    return trace


def _suggested_chat_actions(query: str, *, domain: str = "finops") -> list[dict[str, Any]]:
    """Action chips shown after the assistant finishes (MCP / API / navigate)."""
    actions: list[dict[str, Any]] = [
        {
            "kind": "mcp",
            "label": "Refresh SQL counts",
            "tool": "azure_sql.table_counts",
            "arguments": {},
        },
        {
            "kind": "mcp",
            "label": "Vector search",
            "tool": "retrieval.vector",
            "arguments": {"query": query, "top_k": 8},
        },
        {
            "kind": "mcp",
            "label": "List scan exports",
            "tool": "filesystem.list",
            "arguments": {"path": "."},
        },
    ]
    try:
        from agentic.config import recommendations_status

        if recommendations_status().enabled and domain in {"finops", "executive", "business", "performance"}:
            actions.append(
                {
                    "kind": "api",
                    "label": "Generate recommendations",
                    "method": "POST",
                    "path": "/api/agentic/recommendations/generate",
                    "body": {"limit": 10},
                }
            )
    except Exception:
        pass
    if domain in {"finops", "executive"}:
        actions.append({"kind": "navigate", "label": "Open AI Insights", "tab": "insights"})
    return actions[:6]


def _scan_data_profile(bundle: dict[str, Any] | None) -> dict[str, int]:
    b = bundle or {}
    return {
        "resources": len(b.get("costs_by_resource") or []),
        "services": len(b.get("costs_by_service") or []),
        "groups": len(b.get("costs_by_resource_group") or []),
        "recommendations": len(b.get("advisor_recommendations") or []),
        "idle_apps": len(b.get("idle_web_apps") or []),
    }


def _kpi_block_guidance(bundle: dict[str, Any] | None, *, analytical: bool) -> str:
    """
    Pre-built KPI template from LIVE SCAN DATA — improves GPT compliance (must open with ```kpi```).
    Values are authoritative; model may adjust labels but must not invent figures.
    """
    if not analytical:
        return ""
    b = bundle or {}
    summary = b.get("summary") or {}
    total_inr = float(summary.get("total_cost_inr") or 0)
    total_usd = float(summary.get("total_cost_usd") or 0)
    total_rg = summary.get("total_resource_groups")
    total_res = summary.get("total_resources")
    costs = b.get("costs_by_resource") or []
    top = costs[0] if costs else {}
    top_name = (top.get("resource_name") or "Top resource").strip()
    top_inr = float(top.get("cost_inr") or 0)
    top_pct = round(100 * top_inr / total_inr, 1) if total_inr > 0 and top_inr else 0.0

    # Dominant service type spend (e.g. SQL)
    service_totals: dict[str, float] = {}
    for row in costs:
        svc = (row.get("service_name") or "Other").split("/")[-1]
        service_totals[svc] = service_totals.get(svc, 0) + float(row.get("cost_inr") or 0)
    top_svc_name, top_svc_inr = ("", 0.0)
    if service_totals:
        top_svc_name, top_svc_inr = max(service_totals.items(), key=lambda x: x[1])
    top_svc_pct = round(100 * top_svc_inr / total_inr, 1) if total_inr > 0 else 0.0

    idle_count = len(b.get("idle_web_apps") or [])
    sig = b.get("signals_summary") or {}

    kpi_rows: list[str] = []
    if total_inr > 0:
        kpi_rows.append(
            f'  {{ "label": "Total Spend", "value": "₹{total_inr:.2f}", "delta": "${total_usd:.2f}", "color": "#6366f1" }}'
        )
    if top_inr > 0:
        kpi_rows.append(
            f'  {{ "label": "Top Driver ({top_name})", "value": "₹{top_inr:.2f}", '
            f'"delta": "{top_pct}% of total", "color": "#ef4444" }}'
        )
    if top_svc_inr > 0:
        kpi_rows.append(
            f'  {{ "label": "{top_svc_name} Total", "value": "₹{top_svc_inr:.2f}", '
            f'"delta": "{top_svc_pct}% of total", "color": "#f97316" }}'
        )
    idle_n = idle_count or sig.get("idle_web_apps") or 0
    if idle_n:
        kpi_rows.append(
            f'  {{ "label": "Idle Web Apps", "value": "{idle_n}", "delta": "Zero traffic 30d", "color": "#eab308" }}'
        )
    if total_res is not None:
        rg_delta = f"{total_rg} RGs" if total_rg is not None else ""
        kpi_rows.append(
            f'  {{ "label": "Total Resources", "value": "{total_res}", "delta": "{rg_delta}", "color": "#22c55e" }}'
        )

    if not kpi_rows:
        return (
            "\nMANDATORY: Start response with ```kpi``` block (3–5 metrics from LIVE SCAN DATA).\n"
        )

    body = ",\n".join(kpi_rows[:5])
    return (
        "\nMANDATORY OPENING — your FIRST output must be this ```kpi``` block (copy values exactly; "
        "do NOT start with prose or a table):\n"
        f"```kpi\n[\n{body}\n]\n```\n"
    )


def _visualization_guidance(
    bundle: dict[str, Any] | None,
    *,
    analytical: bool,
    wants_recommendations: bool = False,
) -> str:
    """Dynamic chart/table requirements based on available scan rows (no extra LLM call)."""
    kpi_block = _kpi_block_guidance(bundle, analytical=analytical)
    if not analytical:
        return ""
    prof = _scan_data_profile(bundle)
    min_charts = 0
    if prof["resources"] >= 2:
        min_charts = 1
    if prof["resources"] >= 2 and (prof["services"] >= 2 or prof["groups"] >= 2):
        min_charts = 2
    if prof["resources"] >= 3 and prof["services"] >= 2 and prof["groups"] >= 2:
        min_charts = 3
    if min_charts == 0:
        return (
            kpi_block
            + "\nVISUALIZATION: Numeric breakdown limited — still emit ```kpi``` first; "
            "one chart if ≥2 comparable values.\n"
        )
    chart_plan = [
        f"- Minimum {min_charts} ```chart``` block(s) required for this data.",
        "- Chart 1: bar chart of costs_by_resource (label=resource_name, value=cost_inr).",
    ]
    if prof["services"] >= 2:
        chart_plan.append(
            "- Chart 2: pie or bar of costs_by_service (% share of total spend)."
        )
    elif prof["groups"] >= 2:
        chart_plan.append(
            "- Chart 2: pie or bar of costs_by_resource_group (% share of total spend)."
        )
    if min_charts >= 3 and prof["groups"] >= 2 and prof["services"] >= 2:
        chart_plan.append(
            "- Chart 3: bar of costs_by_resource_group OR advisor savings by impact."
        )
    narrative = [
        "NARRATIVE (mandatory — mixed leadership + DevOps audience):",
        "- After KPI: ## Executive Summary (2–4 sentences with lead finding and concentration %).",
        "- ## Detailed Cost Breakdown + full markdown table.",
        "- ## Top Cost Drivers by Resource → bar chart → ### Key Takeaway (factual only — no optimization advice).",
        "- ## Spend Distribution → pie/bar chart → ### Key Takeaway (factual only).",
        "- NEVER stack two ```chart``` blocks without ### Key Takeaway prose between them.",
    ]
    if wants_recommendations:
        narrative.append(
            "- User asked for recommendations → add ## Recommended Actions with 3–5 bullets."
        )
    else:
        narrative.append(
            "- User asked for DATA only → skip ## Recommended Actions entirely. "
            "Do NOT append static follow-up questions — UI generates contextual follow-ups."
        )
    return (
        kpi_block
        + "\nVISUALIZATION PLAN (follow exactly — data is in LIVE SCAN DATA):\n"
        + "\n".join(chart_plan)
        + "\n"
        + "\n".join(narrative)
        + "\n"
    )


def _planner_evidence_system(
    base_system: str,
    result: Any,
    tool_trace: list[dict[str, Any]],
    scan_bundle: dict[str, Any] | None = None,
    *,
    analytical: bool = True,
    wants_recommendations: bool = False,
) -> str:
    """Inject compressed retrieval evidence plus live scan bundle for rich answers."""
    used = [
        t["label"]
        for t in tool_trace
        if t.get("status") == "complete" and int(t.get("hits") or 0) >= 0
    ]
    evidence = (result.compressed_context or "").strip() or "(No evidence chunks retrieved.)"
    citations = result.citations or []
    cite_lines = []
    for c in citations[:10]:
        if isinstance(c, dict):
            cite_lines.append(f"- {c.get('title') or c.get('source') or 'source'}")
        else:
            cite_lines.append(f"- {c}")
    cite_block = "\n".join(cite_lines) if cite_lines else ""
    scan_block = _format_scan_bundle_block(scan_bundle or {})
    viz_block = _visualization_guidance(
        scan_bundle, analytical=analytical, wants_recommendations=wants_recommendations
    )
    return (
        f"{base_system}\n\n"
        "DATA PRIORITY (accuracy): LIVE SCAN DATA > MCP evidence > conversation history.\n"
        "Never invent numbers. Chart values MUST match the table and LIVE SCAN DATA exactly.\n"
        f"Tools invoked: {', '.join(used) if used else 'planner retrieval pipeline'}\n"
        f"Evidence hits: {len(result.hits or [])}\n"
        f"{viz_block}\n"
        f"{scan_block}"
        f"--- RETRIEVED EVIDENCE (MCP) ---\n{evidence}\n--- END EVIDENCE ---\n"
        + (f"\nSources:\n{cite_block}\n" if cite_block else "")
    )


@router.post("/api/finops-chat/agentic-stream")
async def finops_agentic_stream(request: Request):
    """
    Planner-first chat stream: MCP retrieval → compressed evidence → one LLM pass.

    SSE event types (Cursor / Claude-style tool visibility):
      - status, tool_trace, tool_done, meta, content_block_delta, actions, error
    """
    bs = _require_auth(request)
    body = await request.json()
    messages = body.get("messages") or []
    provider, model = _resolve_request_model(body)
    max_tokens = int(body.get("max_tokens") or 2000)
    system = body.get("system") or SYSTEM_PROMPT

    if not messages:
        raise HTTPException(status_code=400, detail="messages array is required")

    selected = bs.auth.get("selected_subs") or []

    # Last user turn drives planner retrieval (skip hidden scan-context payload)
    user_query = ""
    for msg in reversed(messages):
        if msg.get("role") != "user":
            continue
        content = (msg.get("content") or "").strip()
        if not content or content.startswith("[SCAN CONTEXT"):
            continue
        if msg.get("hidden"):
            continue
        user_query = content
        break
    if not user_query:
        raise HTTPException(status_code=400, detail="No user message found")

    from agentic.planner.chat_routing import is_analytical_chat_query, is_recommendation_query

    analytical = is_analytical_chat_query(user_query)
    wants_recommendations = is_recommendation_query(user_query)
    output_budget = chat_output_max_tokens(provider, model, max_tokens, analytical=analytical)
    scan_bundle = await _load_chat_scan_bundle(selected)
    llm_messages = _messages_for_llm(messages, agentic=True)

    async def generate():
        try:
            from agentic.config import is_agentic_enabled, planner_status
            from agentic.planner.classifier import classify_request
            from agentic.planner.chat_routing import route_chat_query
            from agentic.planner.models import PlannerRequest
            from agentic.planner.pipeline import run_planner

            p = planner_status()
            if not (is_agentic_enabled() and p.enabled and p.configured):
                yield _sse_error("Agentic planner is not enabled on this deployment.")
                return

            classification = classify_request(user_query)
            route = route_chat_query(user_query, classification)
            analytical = is_analytical_chat_query(user_query, route.query_pattern)

            yield _sse_event(
                "routing",
                pattern=route.query_pattern,
                reason=route.route_reason,
                legs=route.legs,
                enabled=route.enabled_legs(),
                analytical=analytical,
            )
            yield _sse_event(
                "status",
                phase="retrieval",
                message=f"Routing: {route.route_reason}",
            )

            planner_req = PlannerRequest(
                query=user_query,
                subscription_ids=list(selected),
                generate_answer=False,
                rerank=route.rerank,
                compress=True,
                top_k=route.top_k,
                max_context_tokens=chat_context_max_tokens(
                    route.max_context_tokens, analytical=analytical
                ),
                chat_mode=True,
            )
            result = await run_planner(planner_req)
            tool_trace = _tool_trace_from_planner(result)

            yield _sse_event(
                "tool_trace",
                tools=tool_trace,
                domain=getattr(result.classification, "domain", None),
                category=getattr(result.classification, "category_slug", None),
            )
            for entry in tool_trace:
                yield _sse_event("tool_done", **entry)

            yield _sse_event(
                "meta",
                hits=len(result.hits or []),
                confidence=(result.confidence.to_dict() if result.confidence else None),
                warnings=result.warnings or [],
            )

            enhanced_system = _planner_evidence_system(
                system, result, tool_trace, scan_bundle,
                analytical=analytical,
                wants_recommendations=wants_recommendations,
            )
            yield _sse_event("status", phase="answer", message="Generating response…")

            got_text = False
            pending_status: list[str] = []
            response_parts: list[str] = []

            def _capture_status(msg: str) -> None:
                pending_status.append(msg)

            output_tokens = chat_output_max_tokens(
                provider, model, max_tokens, analytical=analytical
            )
            usage_raw: dict[str, Any] = {}

            try:
                async for text in _astream_with_resilience(
                    primary_provider=provider,
                    messages=llm_messages,
                    system=enhanced_system,
                    model=model,
                    max_tokens=output_tokens,
                    on_status=_capture_status,
                    usage_out=usage_raw,
                ):
                    got_text = True
                    response_parts.append(text)
                    for sm in pending_status:
                        yield _sse_event("status", phase="answer", message=sm)
                    pending_status.clear()
                    yield _sse_chunk(text)
            except Exception as llm_exc:
                log.warning("finops_chat.llm_failed", provider=provider, error=str(llm_exc)[:200])
                if result.hits and not got_text:
                    yield _sse_event(
                        "status",
                        phase="answer",
                        message="AI unavailable — showing retrieved evidence…",
                    )
                    fallback = _format_evidence_fallback(result, user_query)
                    yield _sse_chunk(fallback)
                else:
                    yield _sse_error(_friendly_llm_error(llm_exc, provider, model))
                    return

            yield _sse_event("actions", items=_suggested_chat_actions(user_query, domain=getattr(result.classification, "domain", None) or "finops"))
            from web.followup_questions import suggest_followup_questions, strip_static_followup_boilerplate

            full_response = strip_static_followup_boilerplate("".join(response_parts))
            followups = suggest_followup_questions(
                user_query,
                full_response,
                scan_bundle,
                query_pattern=route.query_pattern,
                wants_recommendations=wants_recommendations,
            )
            if followups:
                yield _sse_event("followups", items=followups)
            completed_tools = [t["tool"] for t in tool_trace if t.get("status") == "complete"]
            yield _sse_event("tool_calls", tools=completed_tools)
            if usage_raw.get("total_tokens") or usage_raw.get("input_tokens"):
                from web.llm_usage import estimate_llm_cost

                yield _sse_event(
                    "usage",
                    **estimate_llm_cost(
                        provider=provider,
                        model=model,
                        input_tokens=usage_raw.get("input_tokens", 0),
                        output_tokens=usage_raw.get("output_tokens", 0),
                    ),
                )
            yield "data: [DONE]\n\n"
        except HTTPException as exc:
            yield _sse_error(str(exc.detail))
        except Exception as exc:
            log.error("finops_chat.agentic_stream_failed", error=str(exc))
            yield _sse_error(_friendly_llm_error(exc, provider, model))

    log.info("finops_chat.agentic_stream_start", provider=provider, model=model, max_tokens=output_budget)
    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@router.get("/api/finops-chat/providers")
async def finops_chat_providers(request: Request):
    """List LLM models and providers for the FinOps chat panel."""
    _require_auth(request)
    models = _catalog_models()
    providers = list_finops_providers()
    default_model_id = pick_default_model_id(models)
    default_provider = pick_default_provider(providers)
    if default_model_id:
        for m in models:
            if m["id"] == default_model_id:
                default_provider = m["provider"]
                break
    return {
        "models": models,
        "default_model_id": default_model_id,
        "providers": providers,
        "default_provider": default_provider,
        "any_configured": bool(models),
        "azure": azure_config_summary(),
    }


@router.get("/api/finops-chat/scan-context")
async def finops_scan_context(request: Request):
    """Slim scan context for the FinOps chat panel (not the full raw export)."""
    bs = _require_auth(request)
    selected = bs.auth.get("selected_subs") or None
    bundle = await _load_chat_scan_bundle(selected)

    if not bundle.get("summary") and not bundle.get("top_cost_drivers"):
        return JSONResponse({"available": False, "message": "No scan data — run a scan first."})

    return {
        "available": True,
        "summary": bundle.get("summary") or {},
        "signals_summary": bundle.get("signals_summary") or {},
        "signals": {
            "top_cost_drivers": bundle.get("top_cost_drivers") or [],
            "idle_web_apps": bundle.get("idle_web_apps") or [],
            "degraded_state": bundle.get("degraded_state") or [],
        },
        "resource_groups": bundle.get("resource_groups") or [],
        "costs_by_service": bundle.get("costs_by_service") or [],
        "costs_by_resource_group": bundle.get("costs_by_resource_group") or [],
        "costs_by_resource": bundle.get("costs_by_resource") or [],
        "advisor_recommendations": bundle.get("advisor_recommendations") or [],
    }


@router.post("/api/chat/stream")
async def chat_stream(request: Request):
    """Stream LLM responses as Server-Sent Events for the FinOps chat panel."""
    _require_auth(request)
    body = await request.json()
    messages = body.get("messages") or []
    provider, model = _resolve_request_model(body)
    max_tokens = int(body.get("max_tokens") or 2000)
    system = body.get("system") or SYSTEM_PROMPT

    if not messages:
        raise HTTPException(status_code=400, detail="messages array is required")

    user_query = ""
    for msg in reversed(messages):
        if msg.get("role") != "user":
            continue
        content = (msg.get("content") or "").strip()
        if not content or content.startswith("[SCAN CONTEXT"):
            continue
        user_query = content
        break

    from agentic.planner.chat_routing import is_analytical_chat_query

    analytical = is_analytical_chat_query(user_query) if user_query else True
    output_budget = chat_output_max_tokens(provider, model, max_tokens, analytical=analytical)
    llm_messages = _messages_for_llm(messages, agentic=False)

    log.info("finops_chat.stream_start", provider=provider, model=model, max_tokens=output_budget)

    def generate():
        usage_raw: dict[str, Any] = {}
        try:
            for text in _stream_with_resilience(
                primary_provider=provider,
                messages=llm_messages,
                system=system,
                model=model,
                max_tokens=output_budget,
                usage_out=usage_raw,
            ):
                yield _sse_chunk(text)
            if usage_raw.get("total_tokens") or usage_raw.get("input_tokens"):
                from web.llm_usage import estimate_llm_cost

                yield _sse_event(
                    "usage",
                    **estimate_llm_cost(
                        provider=provider,
                        model=model,
                        input_tokens=usage_raw.get("input_tokens", 0),
                        output_tokens=usage_raw.get("output_tokens", 0),
                    ),
                )
            if user_query:
                yield _sse_event("actions", items=_suggested_chat_actions(user_query))
            yield "data: [DONE]\n\n"
        except HTTPException as exc:
            log.error("finops_chat.stream_failed", provider=provider, error=exc.detail)
            yield _sse_error(str(exc.detail))
        except Exception as exc:
            log.error("finops_chat.stream_failed", provider=provider, error=str(exc))
            yield _sse_error(_friendly_llm_error(exc, provider, model))

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@router.post("/api/finops-chat/export")
async def finops_chat_export(request: Request):
    """Generate a PDF or PPTX leadership report from one response or full conversation."""
    _require_auth(request)
    body = await request.json()
    fmt = (body.get("format") or "").lower().strip()
    mode = (body.get("mode") or "message").lower().strip()
    provider = body.get("provider")

    if fmt not in ("pdf", "pptx"):
        raise HTTPException(status_code=400, detail="format must be 'pdf' or 'pptx'")

    import asyncio

    loop = asyncio.get_running_loop()

    if mode == "conversation":
        turns = body.get("turns") or []
        if not turns:
            raise HTTPException(status_code=400, detail="turns is required for conversation export")

        def _run_conversation():
            from exporters.chat_response_export import export_chat_conversation

            return export_chat_conversation(turns=turns, fmt=fmt, provider=provider)

        runner = _run_conversation
    else:
        user_prompt = (body.get("user_prompt") or body.get("prompt") or "").strip()
        segments = body.get("segments") or []
        raw_text = body.get("raw_text") or body.get("rawText")

        if not user_prompt:
            raise HTTPException(status_code=400, detail="user_prompt is required for the report filename")

        def _run_message():
            from exporters.chat_response_export import export_chat_response

            return export_chat_response(
                user_prompt=user_prompt,
                segments=segments,
                raw_text=raw_text,
                fmt=fmt,
                provider=provider,
            )

        runner = _run_message

    try:
        result = await loop.run_in_executor(None, runner)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        log.error("finops_chat.export_failed", format=fmt, mode=mode, error=str(exc))
        raise HTTPException(status_code=500, detail=f"Export failed: {exc}") from exc

    return {
        **result,
        "download_url": f"/api/finops-chat/export/download/{result['filename']}",
    }


@router.get("/api/finops-chat/export/download/{filename}")
async def finops_chat_export_download(filename: str, request: Request):
    """Download a generated report from response-dir."""
    _require_auth(request)
    from fastapi.responses import FileResponse

    from exporters.chat_response_export import resolve_export_path

    try:
        path = resolve_export_path(filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not path.is_file():
        raise HTTPException(status_code=404, detail="Report file not found")

    media = (
        "application/pdf"
        if path.suffix.lower() == ".pdf"
        else "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    )
    return FileResponse(path, media_type=media, filename=path.name)

