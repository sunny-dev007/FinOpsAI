"""
AI Infrastructure Analyst
==========================
Calls OpenAI (or Azure OpenAI) to perform deep analysis of the infrastructure
scan report and returns structured recommendations with savings estimates.

Supports:
  - Standard OpenAI  (OPENAI_API_KEY set, AZURE_OPENAI_ENDPOINT blank)
  - Azure OpenAI     (AZURE_OPENAI_ENDPOINT set — takes precedence)

The analysis is saved to scan_exports/azure_ai_analysis_latest.json so the
dashboard can display it without re-calling the API on every page load.
"""

from __future__ import annotations

import json
import asyncio
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from utils.logger import get_logger

log = get_logger(__name__)

_PROJECT_ROOT = Path(__file__).parent.parent
EXPORT_DIR    = _PROJECT_ROOT / "scan_exports"
ANALYSIS_FILE = EXPORT_DIR / "azure_ai_analysis_latest.json"

# ── Prompt ─────────────────────────────────────────────────────────────────────

_SYSTEM = (
    "You are a senior Azure cloud architect and FinOps specialist. "
    "Analyze infrastructure scan reports and return ONLY valid JSON — no markdown fences, no prose outside JSON."
)

_USER_TEMPLATE = """\
Analyze the Azure infrastructure scan report below and return a JSON object with this exact schema.
All fields are required. Use null for unknown numeric values.

{{
  "executive_summary": "2-3 sentence C-level summary of the infrastructure state and key opportunity",
  "infrastructure_health_score": <integer 0-100, 100 = fully optimised>,
  "health_score_rationale": "one sentence explaining the score",
  "total_estimated_monthly_savings_inr": <number or null>,
  "total_estimated_monthly_savings_usd": <number or null>,
  "key_findings": [
    "Specific finding 1 (include resource names where possible)",
    "Specific finding 2",
    "Specific finding 3"
  ],
  "recommendations": [
    {{
      "priority": "High",
      "category": "Cost",
      "title": "Short action title",
      "detail": "Exact action to take — include resource name, SKU, region",
      "resource_name": "resource name or null",
      "estimated_monthly_savings_inr": <number or null>,
      "effort": "Low",
      "timeline": "This week"
    }}
  ],
  "risk_highlights": [
    "Risk description 1",
    "Risk description 2"
  ],
  "optimization_roadmap": {{
    "this_week":    ["Action 1", "Action 2"],
    "this_month":   ["Action 1", "Action 2"],
    "this_quarter": ["Action 1", "Action 2"]
  }},
  "quick_wins_summary": "One paragraph summarising the most impactful quick wins"
}}

Be specific. Use the exact resource names, SKU names, and cost figures from the report.
Sort recommendations by estimated_monthly_savings_inr descending (highest savings first).

--- INFRASTRUCTURE SCAN REPORT START ---
{context}
--- INFRASTRUCTURE SCAN REPORT END ---
"""


# ── OpenAI client factory ──────────────────────────────────────────────────────

def _make_client():
    """
    Build the right OpenAI client based on settings.
    Returns (client, deployment_name, api_version_or_none).
    """
    from config.settings import get_settings
    cfg = get_settings()

    endpoint = (cfg.azure_openai_endpoint or "").strip()

    if endpoint:
        from web.finops_models import get_azure_openai_client

        client, deployment, api_ver = get_azure_openai_client()
        log.info("ai_analyst.client", provider="azure_openai", deployment=deployment, api_version=api_ver)
        return client, deployment, api_ver

    # ── Standard OpenAI ────────────────────────────────────────────────────────
    if not cfg.openai_api_key:
        raise ValueError(
            "No AI credentials configured. Set OPENAI_API_KEY (and optionally "
            "AZURE_OPENAI_ENDPOINT) in your .env file."
        )

    from openai import OpenAI
    client = OpenAI(api_key=cfg.openai_api_key)
    log.info("ai_analyst.client", provider="openai", model=cfg.openai_api_model)
    return client, cfg.openai_api_model, None


# ── Context builder ────────────────────────────────────────────────────────────

def _load_context() -> str:
    """
    Load the latest Markdown context file. If it doesn't exist, return a
    message that will prompt the export to be generated first.
    """
    md_file = EXPORT_DIR / "azure_context_latest.md"
    if md_file.exists():
        content = md_file.read_text(encoding="utf-8")
        # Trim very large files to stay well within token limits.
        # GPT-4o-mini has 128k context; ~400 chars per token → cap at ~400k chars.
        if len(content) > 400_000:
            content = content[:400_000] + "\n\n[... truncated for token limit ...]"
        return content
    return "(No scan report available — run generate_scan_report() first.)"


# ── Main entry point ───────────────────────────────────────────────────────────

async def run_ai_analysis(context_override: str | None = None) -> dict[str, Any]:
    """
    Run AI deep analysis on the latest scan report.

    Parameters
    ----------
    context_override : str, optional
        Supply a custom Markdown context instead of reading from disk.

    Returns
    -------
    dict with analysis results + metadata.
    Saved to scan_exports/azure_ai_analysis_latest.json.
    """
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)

    context = context_override or _load_context()

    if "(No scan report available" in context:
        return {
            "error":    "No scan report found. Run a scan first.",
            "available": False,
        }

    try:
        client, model, _api_ver = _make_client()
    except ValueError as exc:
        log.error("ai_analyst.no_credentials", error=str(exc))
        return {"error": str(exc), "available": False}

    prompt = _USER_TEMPLATE.format(context=context)

    log.info("ai_analyst.calling_api", model=model, context_chars=len(context))

    loop = asyncio.get_running_loop()

    try:
        def _call():
            return client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system",  "content": _SYSTEM},
                    {"role": "user",    "content": prompt},
                ],
                response_format={"type": "json_object"},
                temperature=0.3,
                max_tokens=4096,
            )

        response = await loop.run_in_executor(None, _call)

    except Exception as exc:
        log.error("ai_analyst.api_error", error=str(exc))
        return {"error": f"OpenAI API error: {exc}", "available": False}

    raw = response.choices[0].message.content or "{}"
    log.info(
        "ai_analyst.response_received",
        model=model,
        tokens_in=response.usage.prompt_tokens,
        tokens_out=response.usage.completion_tokens,
    )

    try:
        analysis = json.loads(raw)
    except json.JSONDecodeError as exc:
        log.error("ai_analyst.json_parse_error", error=str(exc), raw=raw[:500])
        return {"error": f"Could not parse AI response as JSON: {exc}", "available": False}

    result = {
        "available":    True,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "model":        model,
        "tokens_used": {
            "prompt":     response.usage.prompt_tokens,
            "completion": response.usage.completion_tokens,
            "total":      response.usage.total_tokens,
        },
        "analysis": analysis,
    }

    ANALYSIS_FILE.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    log.info("ai_analyst.saved", path=str(ANALYSIS_FILE))

    return result
