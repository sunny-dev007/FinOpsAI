"""
Category-scoped AI Insights — grounded in scan SQL + rule-based signals.

Each category receives ONLY its relevant structured data (never the full estate dump)
to minimise hallucination. LLM calls are optional and one category at a time.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from utils.logger import get_logger

log = get_logger(__name__)

_PROJECT_ROOT = Path(__file__).parent.parent
EXPORT_DIR = _PROJECT_ROOT / "scan_exports"
INSIGHTS_CACHE_DIR = EXPORT_DIR / "ai_insights"

CATEGORIES: dict[str, dict[str, Any]] = {
    "cost": {
        "title": "Cost Optimizer",
        "subtitle": "Spend drivers, idle billable resources, Advisor cost savings",
        "icon": "currency",
        "color": "emerald",
        "signal_keys": ["top_cost_drivers", "idle_web_apps", "zero_transaction_storage"],
        "advisor_categories": ["Cost", "HighAvailability"],
    },
    "compliance_security": {
        "title": "Compliance & Security",
        "subtitle": "Advisor security findings, degraded resources, governance gaps",
        "icon": "shield",
        "color": "sky",
        "signal_keys": ["degraded_state", "no_metrics"],
        "advisor_categories": ["Security", "OperationalExcellence", "Reliability"],
    },
    "utilization": {
        "title": "Utilization Analysis",
        "subtitle": "Under-utilised compute, idle apps, over-provisioned memory",
        "icon": "chart",
        "color": "violet",
        "signal_keys": [
            "underutilised_compute",
            "idle_web_apps",
            "high_memory_pressure",
            "zero_transaction_storage",
        ],
        "advisor_categories": ["Performance"],
    },
}

_SYSTEM = (
    "You are an Azure FinOps analyst. You MUST answer using ONLY the JSON evidence provided. "
    "Never invent resource names, costs, or recommendations not present in the evidence. "
    "If evidence is empty for a question, say so explicitly. "
    "Return ONLY valid JSON matching the requested schema — no markdown fences."
)

_ANALYSIS_SCHEMA = """{{
  "summary": "2-3 sentences for leadership — cite specific resource names and numbers from evidence",
  "confidence": "high|medium|low based on evidence completeness",
  "priority_actions": [
    {{
      "title": "Short action title",
      "resource_name": "exact name from evidence or null",
      "impact": "High|Medium|Low",
      "detail": "Specific action referencing evidence fields only",
      "estimated_savings_inr": number or null
    }}
  ],
  "risks_if_ignored": ["Risk tied to evidence item 1", "Risk 2"],
  "evidence_gaps": ["What data is missing, if any"]
}}"""

_CHAT_SYSTEM = (
    "You are an Azure FinOps assistant for a connected Azure subscription scan. "
    "Answer ONLY using CATEGORY EVIDENCE JSON, SEARCH SNIPPETS, and CONVERSATION HISTORY. "
    "Follow-up questions refer to resources and topics from prior turns — resolve them from history and evidence. "
    "Never give generic Azure advice unrelated to the evidence. "
    "Cite exact resource_name, resource_group, costs, and metrics when available. "
    "Respond in clear plain-language prose with short paragraphs and numbered steps when helpful. "
    "NEVER respond with JSON, code blocks, or markdown fences — only human-readable text. "
    "Only say 'Not found in the current scan data for this category' if the topic truly cannot "
    "be resolved from evidence or conversation history. "
    "Keep answers concise, actionable, and under 250 words."
)


def format_chat_reply(raw: str) -> str:
    """Convert AI replies (including accidental JSON) into readable prose."""
    text = (raw or "").strip()
    if not text:
        return text

    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text).strip()

    # Extract embedded JSON object/array if wrapped in prose
    if not (text.startswith("{") or text.startswith("[")):
        match = re.search(r"(\{[\s\S]*\}|\[[\s\S]*\])", text)
        if match:
            candidate = match.group(1)
            try:
                json.loads(candidate)
                text = candidate
            except json.JSONDecodeError:
                pass

    if text.startswith("{") or text.startswith("["):
        try:
            parsed = json.loads(text)
            return _json_to_prose(parsed).strip()
        except json.JSONDecodeError:
            pass

    return text


def _resource_dict_to_prose(d: dict[str, Any]) -> str:
    """Turn resource/cost JSON blobs into a short human summary."""
    lines: list[str] = []
    name = d.get("resource_name") or d.get("name")
    rg = d.get("resource_group")
    rtype = d.get("resource_type") or d.get("type")

    if name:
        title = str(name)
        if rg:
            title += f" · {rg}"
        lines.append(title)
    if rtype:
        short_type = str(rtype).split("/")[-1] if "/" in str(rtype) else str(rtype)
        lines.append(f"Type: {short_type.replace('_', ' ')}")

    notes = d.get("notes") or d.get("summary") or d.get("description") or d.get("detail")
    if isinstance(notes, str) and notes.strip():
        lines.append(notes.strip())

    cost_bits: list[str] = []
    if d.get("total_cost_inr") is not None:
        cost_bits.append(f"INR {d['total_cost_inr']:,.2f}" if isinstance(d["total_cost_inr"], (int, float)) else f"INR {d['total_cost_inr']}")
    elif d.get("cost_inr") is not None:
        cost_bits.append(f"INR {d['cost_inr']:,.2f}" if isinstance(d["cost_inr"], (int, float)) else f"INR {d['cost_inr']}")
    if d.get("total_cost_usd") is not None:
        cost_bits.append(f"USD {d['total_cost_usd']:,.2f}" if isinstance(d["total_cost_usd"], (int, float)) else f"USD {d['total_cost_usd']}")
    elif d.get("cost_usd") is not None:
        cost_bits.append(f"USD {d['cost_usd']:,.2f}" if isinstance(d["cost_usd"], (int, float)) else f"USD {d['cost_usd']}")
    if cost_bits:
        lines.append("Total cost: " + " · ".join(cost_bits))

    months = d.get("billing_months")
    if isinstance(months, list) and months:
        lines.append("Billing months: " + ", ".join(str(m) for m in months))

    metric = d.get("metric")
    value = d.get("value")
    if metric and value is not None:
        lines.append(f"{str(metric).replace('_', ' ').title()}: {value}")

    rec = d.get("recommended_action") or d.get("recommendation")
    if isinstance(rec, str) and rec.strip() and rec not in (notes or ""):
        lines.append(f"Recommended: {rec.strip()}")

    if len(lines) > 1 or (lines and not notes):
        return "\n\n".join(lines)

    return _json_to_prose_fallback(d)


def _json_to_prose_fallback(value: dict[str, Any]) -> str:
    lines: list[str] = []
    for k, v in value.items():
        if v is None or v == "":
            continue
        label = k.replace("_", " ").strip().title()
        if isinstance(v, (list, dict)):
            nested = _json_to_prose(v)
            if nested:
                lines.append(f"{label}:\n{nested}")
        else:
            lines.append(f"{label}: {v}")
    return "\n".join(lines)


def _json_to_prose(value: Any, depth: int = 0) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        lines: list[str] = []
        for i, item in enumerate(value, 1):
            if isinstance(item, dict):
                title = (
                    item.get("title")
                    or item.get("recommendation")
                    or item.get("detail")
                    or item.get("resource_name")
                )
                if title:
                    lines.append(f"{i}. {title}")
                    for key in ("detail", "resource_name", "recommended_action", "impact"):
                        extra = item.get(key)
                        if extra and str(extra) != str(title):
                            lines.append(f"   • {extra}")
                else:
                    lines.append(f"{i}. {_json_to_prose(item, depth + 1)}")
            else:
                lines.append(f"{i}. {_json_to_prose(item, depth + 1)}")
        return "\n".join(lines)
    if isinstance(value, dict):
        if value.get("resource_name") or value.get("resource_id"):
            return _resource_dict_to_prose(value)
        for key in (
            "summary", "recommendation", "reply", "answer", "message", "response",
            "notes", "description", "detail",
        ):
            if isinstance(value.get(key), str) and value[key].strip():
                return value[key].strip()
        parts: list[str] = []
        for key in ("priority_actions", "recommendations", "actions", "steps", "risks_if_ignored"):
            if key in value:
                parts.append(_json_to_prose(value[key], depth + 1))
        if parts:
            return "\n\n".join(p for p in parts if p)
        return _json_to_prose_fallback(value)
    return str(value)


def build_search_query(message: str, history: list[dict[str, str]] | None = None) -> str:
    """Combine current message with recent turns so follow-ups retrieve relevant snippets."""
    parts = [message.strip()]
    for turn in reversed(history or []):
        role = turn.get("role")
        content = (turn.get("content") or "").strip()
        if role in ("user", "assistant") and content:
            parts.append(content)
        if len(parts) >= 5:
            break
    combined = " ".join(reversed(parts))
    return combined[:600]


def build_connected_sources(
    category: str,
    context: dict[str, Any],
    finding_count: int = 0,
) -> list[dict[str, str]]:
    """Documents/data sources wired into the chatbot for transparency."""
    from config.settings import get_settings

    cat = _valid_category(category)
    cfg = get_settings()
    scan_id = context.get("scan_id") or "latest"
    prefix = cfg.blob_storage_prefix or "reports"
    container = cfg.blob_storage_container or "azurescannerreport"

    sources: list[dict[str, str]] = [
        {
            "id": "sql_signals",
            "label": "Scan signals (SQL)",
            "description": f"Rule-based findings · scan {scan_id}",
            "icon": "database",
        },
        {
            "id": "category_evidence",
            "label": CATEGORIES[cat]["title"],
            "description": f"{finding_count} verified finding(s) in this category",
            "icon": "chart",
        },
        {
            "id": "advisor",
            "label": "Azure Advisor",
            "description": f"{len(context.get('advisor_recommendations') or [])} recommendation(s) loaded",
            "icon": "advisor",
        },
    ]

    if cfg.blob_storage_configured:
        blob_path = f"{container}/{prefix}/{scan_id}"
        sources.extend(
            [
                {
                    "id": "blob_context",
                    "label": "azure_context.md",
                    "description": f"Blob · {blob_path}/azure_context.md",
                    "icon": "document",
                },
                {
                    "id": "blob_signals",
                    "label": "azure_signals.json",
                    "description": f"Blob · {blob_path}/azure_signals.json",
                    "icon": "document",
                },
                {
                    "id": "blob_data",
                    "label": "azure_data.json",
                    "description": f"Blob · {blob_path}/azure_data.json",
                    "icon": "document",
                },
            ]
        )

    if cfg.ai_search_configured:
        sources.append(
            {
                "id": "ai_search",
                "label": f"AI Search · {cfg.ai_search_index}",
                "description": "Indexed Markdown reports for retrieval",
                "icon": "search",
            }
        )

    if ai_credentials_available():
        sources.append(
            {
                "id": "azure_openai",
                "label": "Azure OpenAI",
                "description": "gpt-4o-mini · category-scoped synthesis",
                "icon": "ai",
            }
        )

    return sources


def _valid_category(category: str) -> str:
    key = (category or "").strip().lower()
    if key not in CATEGORIES:
        raise ValueError(f"Unknown category: {category}. Choose: {', '.join(CATEGORIES)}")
    return key


def _load_signals_payload() -> dict[str, Any]:
    path = EXPORT_DIR / "azure_signals_latest.json"
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        log.warning("ai_insights.signals_load_failed", error=str(exc))
        return {}


def _finding(
    *,
    finding_id: str,
    severity: str,
    title: str,
    resource_name: str,
    resource_group: str = "",
    resource_type: str = "",
    detail: str = "",
    metric: str = "",
    value: str = "",
    cost_inr: Optional[float] = None,
    source: str = "signal",
    action: str = "",
) -> dict[str, Any]:
    return {
        "id": finding_id,
        "severity": severity,
        "title": title,
        "resource_name": resource_name,
        "resource_group": resource_group,
        "resource_type": resource_type,
        "detail": detail,
        "metric": metric,
        "value": value,
        "cost_inr": cost_inr,
        "source": source,
        "recommended_action": action,
    }


def _severity_from_impact(impact: Optional[str]) -> str:
    mapping = {"high": "high", "medium": "medium", "low": "low"}
    return mapping.get((impact or "").lower(), "medium")


def build_rule_findings(category: str, signals: dict, advisor_rows: list[dict]) -> list[dict]:
    """Convert raw signals + advisor rows into uniform finding cards."""
    cat = _valid_category(category)
    cfg = CATEGORIES[cat]
    findings: list[dict] = []
    idx = 0

    for key in cfg["signal_keys"]:
        for item in signals.get(key) or []:
            idx += 1
            if key == "top_cost_drivers":
                findings.append(
                    _finding(
                        finding_id=f"{cat}-cost-{idx}",
                        severity="high" if float(item.get("total_inr") or 0) > 1000 else "medium",
                        title="Top cost driver",
                        resource_name=item.get("resource_name") or "—",
                        resource_group=item.get("resource_group") or "",
                        resource_type=item.get("resource_type") or "",
                        detail=f"Billed across {len(item.get('months') or [])} month(s) in scan window",
                        metric="Total INR",
                        value=f"₹{float(item.get('total_inr') or 0):,.2f}",
                        cost_inr=float(item.get("total_inr") or 0) or None,
                        source="cost_data",
                        action="Review SKU, reserved instances, or shutdown if unused.",
                    )
                )
            elif key == "underutilised_compute":
                findings.append(
                    _finding(
                        finding_id=f"{cat}-under-{idx}",
                        severity="high",
                        title="Under-utilised compute",
                        resource_name=item.get("resource_name") or "—",
                        resource_group=item.get("resource_group") or "",
                        resource_type=item.get("resource_type") or "",
                        detail=item.get("recommendation") or "",
                        metric="Avg CPU %",
                        value=f"{item.get('cpu_avg_pct')}%",
                        cost_inr=item.get("est_cost_inr"),
                        source="metrics",
                        action="Downsize SKU, stop VM, or consolidate workloads.",
                    )
                )
            elif key == "idle_web_apps":
                findings.append(
                    _finding(
                        finding_id=f"{cat}-idle-{idx}",
                        severity="high",
                        title="Idle web application",
                        resource_name=item.get("resource_name") or "—",
                        resource_group=item.get("resource_group") or "",
                        resource_type="microsoft.web/sites",
                        detail=item.get("recommendation") or "",
                        metric="Requests (30d)",
                        value="0",
                        cost_inr=item.get("est_cost_inr"),
                        source="metrics",
                        action="Verify ownership; stop or delete if decommissioned.",
                    )
                )
            elif key == "high_memory_pressure":
                findings.append(
                    _finding(
                        finding_id=f"{cat}-mem-{idx}",
                        severity="high",
                        title="Over-utilised memory",
                        resource_name=item.get("resource_name") or "—",
                        resource_group=item.get("resource_group") or "",
                        resource_type=item.get("resource_type") or "",
                        detail=item.get("recommendation") or "",
                        metric="Avg memory %",
                        value=f"{item.get('mem_avg')}%",
                        source="metrics",
                        action="Scale up SKU or optimise application memory usage.",
                    )
                )
            elif key == "zero_transaction_storage":
                findings.append(
                    _finding(
                        finding_id=f"{cat}-stor-{idx}",
                        severity="medium",
                        title="Unused storage account",
                        resource_name=item.get("resource_name") or "—",
                        resource_group=item.get("resource_group") or "",
                        resource_type="microsoft.storage/storageaccounts",
                        detail=item.get("recommendation") or "",
                        metric="Transactions (30d)",
                        value="0",
                        cost_inr=item.get("est_cost_inr"),
                        source="metrics",
                        action="Audit contents; delete or move to Cool/Archive tier.",
                    )
                )
            elif key == "degraded_state":
                findings.append(
                    _finding(
                        finding_id=f"{cat}-deg-{idx}",
                        severity="high",
                        title="Degraded provisioning state",
                        resource_name=item.get("resource_name") or "—",
                        resource_group=item.get("resource_group") or "",
                        resource_type=item.get("resource_type") or "",
                        detail=item.get("recommendation") or "",
                        metric="State",
                        value=str(item.get("provisioning_state") or "Unknown"),
                        source="inventory",
                        action="Investigate in Azure Portal; remediate or remove.",
                    )
                )
            elif key == "no_metrics":
                findings.append(
                    _finding(
                        finding_id=f"{cat}-nom-{idx}",
                        severity="medium",
                        title="No telemetry collected",
                        resource_name=item.get("resource_name") or "—",
                        resource_group=item.get("resource_group") or "",
                        resource_type=item.get("resource_type") or "",
                        detail=item.get("recommendation") or "",
                        metric="Monitor coverage",
                        value="Missing",
                        source="inventory",
                        action="Enable diagnostics or verify resource is running.",
                    )
                )

    for rec in advisor_rows:
        idx += 1
        savings = rec.get("savings_amount")
        findings.append(
            _finding(
                finding_id=f"{cat}-adv-{idx}",
                severity=_severity_from_impact(rec.get("impact")),
                title=rec.get("short_description") or rec.get("name") or "Advisor recommendation",
                resource_name=rec.get("resource_name") or "Subscription-level",
                resource_group=rec.get("resource_group") or "",
                resource_type=rec.get("resource_type") or "",
                detail=(rec.get("problem") or rec.get("solution") or "")[:500],
                metric="Advisor impact",
                value=str(rec.get("impact") or "—"),
                cost_inr=float(savings) if savings and rec.get("savings_currency") == "INR" else None,
                source="advisor",
                action=rec.get("solution") or "Follow Azure Advisor guidance.",
            )
        )

    severity_order = {"high": 0, "medium": 1, "low": 2}
    findings.sort(key=lambda f: (severity_order.get(f["severity"], 9), -(f.get("cost_inr") or 0)))
    return findings


def build_category_context(
    category: str,
    signals_payload: dict[str, Any],
    advisor_rows: list[dict],
) -> dict[str, Any]:
    """Structured evidence bundle for one category — safe to pass to LLM."""
    cat = _valid_category(category)
    signals = signals_payload.get("signals") or {}
    cfg = CATEGORIES[cat]

    signal_slice: dict[str, list] = {}
    for key in cfg["signal_keys"]:
        signal_slice[key] = signals.get(key) or []

    return {
        "category": cat,
        "scan_id": signals_payload.get("scan_id"),
        "generated_at": signals_payload.get("generated_at"),
        "subscription_ids": signals_payload.get("subscription_ids") or [],
        "signals_summary": signals_payload.get("signals_summary") or {},
        "signals": signal_slice,
        "advisor_recommendations": advisor_rows[:25],
        "finding_count": len(build_rule_findings(cat, signals, advisor_rows)),
    }


def _analysis_cache_path(category: str) -> Path:
    INSIGHTS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    return INSIGHTS_CACHE_DIR / f"{category}_analysis.json"


def get_cached_analysis(category: str) -> Optional[dict[str, Any]]:
    path = _analysis_cache_path(_valid_category(category))
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def ai_credentials_available() -> bool:
    from config.settings import get_settings

    cfg = get_settings()
    return bool(cfg.openai_api_key or cfg.azure_openai_endpoint)


async def run_category_analysis(
    category: str,
    context: dict[str, Any],
) -> dict[str, Any]:
    """Run scoped LLM analysis for one category. Requires OpenAI/Azure OpenAI credentials."""
    cat = _valid_category(category)
    cfg = CATEGORIES[cat]

    if not ai_credentials_available():
        return {
            "available": False,
            "category": cat,
            "error": (
                "AI credentials not configured. Set OPENAI_API_KEY or AZURE_OPENAI_ENDPOINT "
                "in App Service settings. Rule-based findings are still available."
            ),
        }

    evidence = json.dumps(context, indent=2, default=str)
    if len(evidence) > 120_000:
        evidence = evidence[:120_000] + "\n...[truncated]"

    user_prompt = f"""Analyze ONLY the {cfg['title']} evidence below for the connected Azure subscription(s).
Do not reference resources outside this JSON. Return JSON matching this schema:

{_ANALYSIS_SCHEMA}

--- EVIDENCE START ---
{evidence}
--- EVIDENCE END ---"""

    from exporters.ai_analyst import _make_client

    try:
        client, model, _ = _make_client()
    except ValueError as exc:
        return {"available": False, "category": cat, "error": str(exc)}

    import asyncio

    loop = asyncio.get_running_loop()

    def _call():
        return client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": _SYSTEM},
                {"role": "user", "content": user_prompt},
            ],
            response_format={"type": "json_object"},
            temperature=0.1,
            max_tokens=2048,
        )

    try:
        response = await loop.run_in_executor(None, _call)
    except Exception as exc:
        log.error("ai_insights.analysis_failed", category=cat, error=str(exc))
        return {"available": False, "category": cat, "error": f"AI API error: {exc}"}

    raw = response.choices[0].message.content or "{}"
    try:
        analysis = json.loads(raw)
    except json.JSONDecodeError as exc:
        return {"available": False, "category": cat, "error": f"Invalid AI JSON: {exc}"}

    result = {
        "available": True,
        "category": cat,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "model": model,
        "scan_id": context.get("scan_id"),
        "tokens_used": {
            "prompt": response.usage.prompt_tokens,
            "completion": response.usage.completion_tokens,
        },
        "analysis": analysis,
    }
    _analysis_cache_path(cat).write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    return result


async def run_insights_chat(
    category: str,
    message: str,
    context: dict[str, Any],
    history: list[dict[str, str]] | None = None,
    search_snippets: list[str] | None = None,
) -> dict[str, Any]:
    """Category-scoped chat — evidence-bound answers only."""
    cat = _valid_category(category)
    if not ai_credentials_available():
        return {
            "available": False,
            "error": "Configure OPENAI_API_KEY or AZURE_OPENAI_ENDPOINT to use the AI assistant.",
        }

    message = (message or "").strip()
    if not message:
        return {"available": False, "error": "Message is required."}

    evidence = json.dumps(context, indent=2, default=str)
    if len(evidence) > 80_000:
        evidence = evidence[:80_000] + "\n...[truncated]"

    snippets_block = ""
    if search_snippets:
        snippets_block = "\n\nSEARCH SNIPPETS:\n" + "\n---\n".join(search_snippets[:5])

    history_block = ""
    if history:
        lines = []
        for turn in (history or [])[-8:]:
            role = turn.get("role", "user")
            content = (turn.get("content") or "").strip()
            if content:
                lines.append(f"{role.upper()}: {content}")
        if lines:
            history_block = "\n\nCONVERSATION HISTORY (resolve follow-ups from this):\n" + "\n".join(lines)

    system_content = (
        f"{_CHAT_SYSTEM}\n\nCATEGORY: {CATEGORIES[cat]['title']}\n\n"
        f"CATEGORY EVIDENCE:\n{evidence}{snippets_block}{history_block}"
    )

    messages: list[dict[str, str]] = [{"role": "system", "content": system_content}]
    for turn in (history or [])[-10:]:
        role = turn.get("role")
        content = turn.get("content")
        if role in ("user", "assistant") and content:
            messages.append({"role": role, "content": content})
    messages.append({"role": "user", "content": message})

    from exporters.ai_analyst import _make_client
    import asyncio

    try:
        client, model, _ = _make_client()
    except ValueError as exc:
        return {"available": False, "error": str(exc)}

    loop = asyncio.get_running_loop()

    def _call():
        return client.chat.completions.create(
            model=model,
            messages=messages,
            temperature=0.2,
            max_tokens=1000,
        )

    try:
        response = await loop.run_in_executor(None, _call)
    except Exception as exc:
        return {"available": False, "error": f"AI API error: {exc}"}

    reply = format_chat_reply(response.choices[0].message.content or "")
    return {
        "available": True,
        "category": cat,
        "reply": reply.strip(),
        "model": model,
    }
