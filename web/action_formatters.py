"""
Format MCP / API action outputs into executive-ready FinOps chat markdown.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any


def _fmt_bytes(n: int | float | None) -> str:
    if n is None:
        return "—"
    val = float(n)
    if val >= 1_048_576:
        return f"{val / 1_048_576:.1f} MB"
    if val >= 1024:
        return f"{val / 1024:.1f} KB"
    return f"{int(val)} B"


def _fmt_inr(v: float | None) -> str:
    if v is None:
        return "—"
    return f"₹{v:,.2f}"


def _fmt_usd(v: float | None) -> str:
    if v is None:
        return "—"
    return f"${v:,.2f}"


def format_action_response(
    *,
    kind: str,
    label: str,
    tool: str | None = None,
    output: Any = None,
    error: str | None = None,
) -> str:
    """Turn raw tool/API output into markdown the chat UI can render."""
    if error:
        return (
            f"## {label}\n\n"
            f"Could not complete this action: **{error}**\n\n"
            "- Verify agentic features are enabled in settings\n"
            "- Run a scan first if the action needs fresh SQL or export data"
        )

    if kind == "mcp" and tool:
        return _format_mcp(label, tool, output)
    if kind == "api":
        return _format_api(label, tool or "", output)
    if kind == "navigate":
        return f"## {label}\n\nSwitched to the **AI Insights** tab on the dashboard."
    return f"## {label}\n\nAction completed."


def _format_mcp(label: str, tool: str, output: Any) -> str:
    if tool == "azure_sql.table_counts":
        return _format_sql_counts(label, output)
    if tool == "filesystem.list":
        return _format_file_list(label, output)
    if tool.startswith("retrieval."):
        return _format_retrieval_hits(label, tool, output)
    if tool == "azure_sql.query":
        return _format_sql_query(label, output)
    return _format_generic(label, tool, output)


def _format_sql_counts(label: str, output: Any) -> str:
    counts = output if isinstance(output, dict) else {}
    total = sum(v for v in counts.values() if isinstance(v, int))
    rows = []
    for table, count in sorted(counts.items()):
        rows.append(f"| {table} | {count if count is not None else 'n/a'} |")
    kpi = json.dumps(
        [
            {"label": "Tables checked", "value": str(len(counts)), "color": "#6366f1"},
            {"label": "Total rows", "value": str(total), "color": "#0ea5e9"},
            {
                "label": "Resources",
                "value": str(counts.get("resource_inventory") or "0"),
                "color": "#10b981",
            },
            {
                "label": "Cost rows",
                "value": str(counts.get("resource_costs") or "0"),
                "color": "#f59e0b",
            },
        ],
        indent=2,
    )
    return (
        f"```kpi\n{kpi}\n```\n\n"
        f"## {label}\n\n"
        "Live row counts from the **azscan** SQL schema — confirms scan data is loaded and queryable.\n\n"
        "| Table | Rows |\n| --- | ---: |\n"
        + "\n".join(rows)
        + "\n\n### Key Takeaway\n"
        "- Use these counts to verify a scan completed before trusting cost or advisor answers.\n"
        "- **resource_costs** and **resource_inventory** should be non-zero after a successful scan."
    )


def _format_file_list(label: str, output: Any) -> str:
    files = output if isinstance(output, list) else []
    if not files:
        return (
            f"## {label}\n\n"
            "No scan export files found under **scan_exports/**. "
            "Run a scan to generate JSON and markdown context files."
        )
    md_files = [f for f in files if not f.get("is_dir") and str(f.get("name", "")).endswith(".md")]
    json_files = [f for f in files if not f.get("is_dir") and str(f.get("name", "")).endswith(".json")]
    kpi = json.dumps(
        [
            {"label": "Total entries", "value": str(len(files)), "color": "#6366f1"},
            {"label": "Markdown reports", "value": str(len(md_files)), "color": "#0ea5e9"},
            {"label": "JSON exports", "value": str(len(json_files)), "color": "#10b981"},
        ],
        indent=2,
    )
    rows = []
    for f in files[:20]:
        name = f.get("name") or "?"
        kind = "Folder" if f.get("is_dir") else "File"
        size = _fmt_bytes(f.get("size")) if not f.get("is_dir") else "—"
        rows.append(f"| {name} | {kind} | {size} |")
    return (
        f"```kpi\n{kpi}\n```\n\n"
        f"## {label}\n\n"
        "Archived scan exports on disk — used for vector ingestion and offline report review.\n\n"
        "| Name | Type | Size |\n| --- | --- | ---: |\n"
        + "\n".join(rows)
        + ("\n\n*Showing first 20 entries.*" if len(files) > 20 else "")
        + "\n\n### Key Takeaway\n"
        "- **azure_context_*.md** files feed semantic search (Qdrant) when auto-ingest is enabled.\n"
        "- **azure_data_*.json** contains the full structured scan snapshot for exports."
    )


def _extract_md_table(text: str) -> str | None:
    """Return first markdown table block from evidence text."""
    lines = text.replace("\\n", "\n").split("\n")
    start = None
    for i, line in enumerate(lines):
        if "|" in line and i + 1 < len(lines) and re.match(r"^[\s|:-]+$", lines[i + 1].strip()):
            start = i
            break
    if start is None:
        return None
    block = []
    for line in lines[start:]:
        if "|" not in line.strip():
            break
        block.append(line.strip())
    return "\n".join(block) if block else None


def format_vector_index_diagnostics() -> str:
    """Human-readable Qdrant + embeddings status for vector-search fallbacks."""
    lines = ["### Vector index trace\n"]
    try:
        from agentic.config import embeddings_status, qdrant_status
        from agentic.ingestion.qdrant_store import collection_info

        q = qdrant_status()
        e = embeddings_status()
        col = collection_info()
        q_ready = q.enabled and q.configured
        e_ready = e.enabled and e.configured
        lines.append("| Check | Status | Detail |")
        lines.append("| --- | --- | --- |")
        lines.append(
            f"| Qdrant | {'ready' if q_ready else 'not ready'} | "
            f"{col.get('points_count', 0)} points · dim {col.get('dim', '?')} |"
        )
        lines.append(
            f"| Embeddings | {'ready' if e_ready else 'not ready'} | "
            f"{e.extras.get('provider', '?')} / {e.extras.get('model', '?')} |"
        )
        if col.get("dim"):
            from agentic.ingestion.embedder import model_for_vector_dim

            lines.append(
                f"| Query model | auto | `{model_for_vector_dim(int(col['dim']))}` "
                f"(must match collection dim) |"
            )
        lines.append("")
        lines.append(
            "**How to get Qdrant vector hits (not SQL fallback):**\n"
            "1. Ensure Qdrant has points — `GET /api/agentic/ingest/status` "
            "(or run `POST /api/agentic/ingest` after a scan).\n"
            "2. Embeddings must use **Azure OpenAI** when `AZURE_OPENAI_ENDPOINT` is set "
            "(your Foundry key is not a public OpenAI key).\n"
            "3. Match embedding model to collection dim "
            "(3072 → `text-embedding-3-large`, 1536 → `text-embedding-3-small`).\n"
            "4. Optional: set `AGENTIC_AUTO_INGEST_AFTER_SCAN=true` to index after each scan.\n"
        )
    except Exception as exc:
        lines.append(f"Diagnostics unavailable: {exc}")
    return "\n".join(lines)


def format_scan_bundle_search(
    label: str,
    query: str,
    bundle: dict[str, Any],
    *,
    vector_reason: str | None = None,
) -> str:
    """Formatted cost evidence from live SQL when Qdrant vector index is empty."""
    costs = bundle.get("costs_by_resource") or []
    summary = bundle.get("summary") or {}
    if not costs:
        drivers = bundle.get("top_cost_drivers") or []
        if drivers:
            costs = [
                {
                    "resource_name": d.get("resource_name") or d.get("name") or "?",
                    "service_name": d.get("service_name") or d.get("resource_type") or "?",
                    "resource_group": d.get("resource_group") or "?",
                    "cost_inr": float(d.get("cost_inr") or d.get("total_cost_inr") or 0),
                }
                for d in drivers
            ]
    if not costs:
        total_inr = float(summary.get("total_cost_inr") or 0)
        total_res = summary.get("total_resources") or 0
        if total_inr > 0 or total_res:
            kpi = json.dumps(
                [
                    {"label": "Total Spend", "value": _fmt_inr(total_inr), "color": "#6366f1"},
                    {"label": "Resources", "value": str(total_res), "color": "#0ea5e9"},
                    {"label": "Source", "value": "SQL summary", "color": "#10b981"},
                ],
                indent=2,
            )
            return (
                f"```kpi\n{kpi}\n```\n\n"
                f"## {label}\n\n"
                "Scan summary data is present in Azure SQL but detailed cost breakdown rows "
                "could not be loaded. Try **Refresh SQL counts** to verify **resource_costs** "
                "has rows, or re-run the costs scanner step.\n\n"
                "To enable semantic vector search, set `AGENTIC_AUTO_INGEST_AFTER_SCAN=true` "
                "and re-run a scan so reports are indexed in Qdrant."
            )
        return (
            f"## {label}\n\n"
            "No scan data found in Azure SQL. **Run a scan** to populate billing data.\n\n"
            "To enable vector search later, set `AGENTIC_AUTO_INGEST_AFTER_SCAN=true` "
            "and re-run a scan so reports are indexed in Qdrant."
        )

    total_inr = float(summary.get("total_cost_inr") or 0) or sum(
        float(r.get("cost_inr") or 0) for r in costs
    )
    top = costs[0]
    top_inr = float(top.get("cost_inr") or 0)
    top_pct = round(100 * top_inr / total_inr, 1) if total_inr > 0 else 0.0

    kpi = json.dumps(
        [
            {"label": "Total Spend", "value": _fmt_inr(total_inr), "color": "#6366f1"},
            {"label": "Resources", "value": str(len(costs)), "color": "#0ea5e9"},
            {
                "label": "Top Driver",
                "value": (top.get("resource_name") or "?")[:20],
                "delta": f"{top_pct}%",
                "color": "#ef4444",
            },
            {"label": "Source", "value": "Live SQL", "color": "#10b981"},
        ],
        indent=2,
    )

    rows = []
    for row in costs[:12]:
        inr = float(row.get("cost_inr") or 0)
        pct = round(100 * inr / total_inr, 1) if total_inr > 0 else 0.0
        rows.append(
            "| {name} | {svc} | {rg} | {inr} | {pct}% |".format(
                name=(row.get("resource_name") or "?")[:32],
                svc=(row.get("service_name") or "?").split("/")[-1][:24],
                rg=(row.get("resource_group") or "?")[:24],
                inr=_fmt_inr(inr),
                pct=pct,
            )
        )

    chart_data = [
        {"label": (r.get("resource_name") or "?")[:28], "value": round(float(r.get("cost_inr") or 0), 2)}
        for r in costs[:8]
    ]
    chart_json = json.dumps(
        {
            "type": "bar",
            "title": "Top Resources by Spend (INR) — Live SQL",
            "caption": f"Query context: {query[:80]}",
            "data": chart_data,
            "config": {"valueKey": "value", "nameKey": "label"},
        },
        indent=2,
    )

    return (
        f"```kpi\n{kpi}\n```\n\n"
        f"## {label}\n\n"
        "*Qdrant vector index had no matches — showing **authoritative live SQL scan data** "
        "instead (same source the AI uses for cost answers).*\n\n"
        + (f"*Reason:* {vector_reason}\n\n" if vector_reason else "")
        + f"**Query context:** {query}\n\n"
        "## Cost evidence (live SQL)\n\n"
        "| Resource | Service | RG | INR | % of total |\n"
        "| --- | --- | --- | ---: | ---: |\n"
        + "\n".join(rows)
        + f"\n\n```chart\n{chart_json}\n```\n\n"
        "### Key Takeaway\n"
        f"- **{(top.get('resource_name') or 'Top resource')}** leads at {_fmt_inr(top_inr)} ({top_pct}% of total).\n"
        "- Figures come directly from `resource_costs` in Azure SQL — use these for leadership reporting.\n"
        + format_vector_index_diagnostics()
    )


def _format_retrieval_hits(label: str, tool: str, output: Any) -> str:
    hits = output if isinstance(output, list) else []
    if not hits:
        return (
            f"## {label}\n\n"
            "No matching evidence found in the vector index. "
            "Run a scan and ensure Qdrant ingestion completed (`AGENTIC_AUTO_INGEST_AFTER_SCAN=true`)."
        )

    tool_name = tool.split(".")[-1].replace("_", " ").title()
    kpi = json.dumps(
        [
            {"label": "Evidence hits", "value": str(len(hits)), "color": "#6366f1"},
            {
                "label": "Top score",
                "value": f"{float(hits[0].get('score') or hits[0].get('rrf_score') or 0):.2f}",
                "color": "#0ea5e9",
            },
            {"label": "Source", "value": tool_name, "color": "#10b981"},
        ],
        indent=2,
    )

    parts = [
        f"```kpi\n{kpi}\n```\n\n",
        f"## {label}\n\n",
        f"Semantic search returned **{len(hits)}** evidence chunk(s) from your indexed scan reports.\n\n",
        "## Top Evidence\n\n",
    ]

    # Prefer first hit with a cost table (common for FinOps queries)
    table_block = None
    for hit in hits[:5]:
        text = (hit.get("text") or "").replace("\\n", "\n")
        table_block = _extract_md_table(text)
        if table_block:
            break

    if table_block:
        parts.append("### Cost & resource evidence\n\n")
        parts.append(table_block)
        parts.append("\n\n")
    else:
        parts.append("| # | Title | Relevance |\n| ---: | --- | ---: |\n")
        for i, hit in enumerate(hits[:8], 1):
            title = (hit.get("title") or hit.get("hit_id") or f"Hit {i}")[:60]
            score = float(hit.get("score") or hit.get("rrf_score") or 0)
            parts.append(f"| {i} | {title} | {score:.2f} |\n")
        parts.append("\n")

    parts.append("### Evidence trace\n\n")
    parts.append("| # | Title | Score | Source file | Scan ID |\n")
    parts.append("| ---: | --- | ---: | --- | --- |\n")
    for i, hit in enumerate(hits[:8], 1):
        meta = hit.get("metadata") or {}
        title = (hit.get("title") or meta.get("title") or hit.get("hit_id") or f"Hit {i}")[:48]
        score = float(hit.get("score") or hit.get("rrf_score") or 0)
        source = (meta.get("source_file") or meta.get("source") or "—")[:36]
        scan_id = (meta.get("scan_id") or "—")[:24]
        parts.append(f"| {i} | {title} | {score:.3f} | {source} | {scan_id} |\n")
    parts.append("\n")

    parts.append("### Key Takeaway\n")
    parts.append(
        "- Vector search surfaces **pre-indexed scan narrative** from Qdrant — "
        "titles/scores above trace which chunks matched.\n"
        "- Cross-check billing figures against live SQL (`resource_costs`) for authoritative numbers.\n"
    )
    return "".join(parts)


def _format_sql_query(label: str, output: Any) -> str:
    data = output if isinstance(output, dict) else {}
    rows = data.get("rows") or []
    if not rows:
        return f"## {label}\n\nQuery returned no rows."
    cols = list(rows[0].keys())
    header = "| " + " | ".join(cols) + " |"
    sep = "| " + " | ".join(["---"] * len(cols)) + " |"
    body = []
    for row in rows[:25]:
        body.append("| " + " | ".join(str(row.get(c, "")) for c in cols) + " |")
    return (
        f"## {label}\n\n"
        f"**{len(rows)}** row(s) returned.\n\n"
        f"{header}\n{sep}\n" + "\n".join(body)
    )


def _format_api(label: str, path: str, output: Any) -> str:
    if "/recommendations/generate" in path:
        return _format_recommendations(label, output)
    return _format_generic(label, path, output)


def _format_recommendations(label: str, output: Any) -> str:
    data = output if isinstance(output, dict) else {}
    recs = data.get("recommendations") or []
    summary = data.get("executive_summary") or {}
    if not recs:
        return (
            f"## {label}\n\n"
            "No recommendations were generated. Ensure a scan has completed and "
            "`RECOMMENDATIONS_ENABLED=true` is set in App Service / `.env`."
        )

    total_inr = sum(float(r.get("estimated_monthly_savings_inr") or 0) for r in recs)
    total_usd = sum(float(r.get("estimated_monthly_savings_usd") or 0) for r in recs)
    p1 = sum(1 for r in recs if r.get("priority") == "P1")

    kpi = json.dumps(
        [
            {"label": "Recommendations", "value": str(len(recs)), "color": "#6366f1"},
            {"label": "P1 (urgent)", "value": str(p1), "color": "#ef4444"},
            {"label": "Monthly savings", "value": _fmt_inr(total_inr), "color": "#10b981"},
            {"label": "USD equivalent", "value": _fmt_usd(total_usd), "color": "#0ea5e9"},
        ],
        indent=2,
    )

    rows = []
    for r in recs[:12]:
        rows.append(
            "| {priority} | {title} | {resource} | {inr} | {complexity} |".format(
                priority=r.get("priority") or "—",
                title=(r.get("title") or "—")[:48],
                resource=(r.get("resource_name") or "—")[:24],
                inr=_fmt_inr(r.get("estimated_monthly_savings_inr")),
                complexity=r.get("implementation_complexity") or "—",
            )
        )

    headline = summary.get("headline") or summary.get("summary") or ""
    parts = [
        f"```kpi\n{kpi}\n```\n\n",
        f"## {label}\n\n",
    ]
    if headline:
        parts.append(f"{headline}\n\n")
    parts.append("## Prioritised recommendations\n\n")
    parts.append("| Priority | Title | Resource | Est. monthly | Complexity |\n")
    parts.append("| --- | --- | --- | ---: | --- |\n")
    parts.extend(row + "\n" for row in rows)
    parts.append("\n## Recommended Actions\n\n")
    for r in recs[:5]:
        title = r.get("title") or "Recommendation"
        step = (r.get("implementation_steps") or ["Review in Azure portal"])[0]
        parts.append(f"- **{title}** — {step}\n")
    return "".join(parts)


def _format_generic(label: str, tool: str, output: Any) -> str:
    if isinstance(output, (dict, list)):
        preview = json.dumps(output, indent=2, default=str)[:800]
    else:
        preview = str(output)[:800]
    return (
        f"## {label}\n\n"
        f"*Source: `{tool or 'action'}` · {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}*\n\n"
        f"```\n{preview}\n```"
    )
