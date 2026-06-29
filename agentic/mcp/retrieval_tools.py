"""
Retrieval leg tools — registered on the MCP Gateway without modifying retrieval modules.
"""

from __future__ import annotations

from typing import Any

from agentic.mcp.models import ToolDefinition
from agentic.retrieval.filters import build_filters
from agentic.retrieval.graph_search import graph_search
from agentic.retrieval.intent import detect_intent
from agentic.retrieval.keyword_search import keyword_search
from agentic.retrieval.models import RetrievalFilters, RetrievalRequest
from agentic.retrieval.sql_search import sql_search
from agentic.retrieval.vector_search import vector_search
from config.settings import get_settings


RETRIEVAL_TOOLS = (
    ("retrieval.vector", "vector", "Semantic vector search via Qdrant"),
    ("retrieval.keyword", "keyword", "Keyword search via Azure AI Search"),
    ("retrieval.sql", "sql", "Structured search via Azure SQL"),
    ("retrieval.graph", "graph", "Knowledge graph expansion"),
)


def list_retrieval_tools() -> list[ToolDefinition]:
    return [
        ToolDefinition(
            name=name,
            adapter="retrieval",
            description=desc,
            input_schema={
                "query": "required",
                "scan_id": "optional",
                "subscription_ids": "optional list",
                "enterprise_category": "optional",
                "top_k": "optional int",
                "resource_hints": "optional list (graph leg)",
            },
        )
        for name, _, desc in RETRIEVAL_TOOLS
    ]


async def invoke_retrieval_tool(tool_name: str, arguments: dict[str, Any]) -> list[dict]:
    """Invoke a retrieval leg; returns serialised hits."""
    leg = tool_name.split(".", 1)[-1]
    query = (arguments.get("query") or "").strip()
    if not query:
        raise ValueError("query is required")

    req = RetrievalRequest(query=query)
    intent = detect_intent(query)
    if arguments.get("enterprise_category"):
        intent.primary_category = arguments["enterprise_category"]
    filters = build_filters(req, intent)
    if arguments.get("scan_id"):
        filters.scan_id = arguments["scan_id"]
    if arguments.get("subscription_ids"):
        filters.subscription_ids = list(arguments["subscription_ids"])
    if arguments.get("enterprise_category"):
        filters.enterprise_category = arguments["enterprise_category"]
    if arguments.get("resource_types"):
        filters.resource_types = list(arguments["resource_types"])
    if arguments.get("billing_months"):
        filters.billing_months = list(arguments["billing_months"])
    if arguments.get("priority"):
        filters.priority = arguments["priority"]

    s = get_settings()
    top_k = int(arguments.get("top_k") or 15)
    hints = list(arguments.get("resource_hints") or intent.resource_hints)

    if leg == "vector":
        hits = await vector_search(query, filters, top_k=top_k)
    elif leg == "keyword":
        hits = await keyword_search(query, filters, top_k=s.retrieval_keyword_top_k)
    elif leg == "sql":
        hits = await sql_search(query, filters, top_k=s.retrieval_sql_top_k)
    elif leg == "graph":
        hits = await graph_search(query, hints, filters, hops=2, top_k=top_k)
    else:
        raise ValueError(f"Unknown retrieval leg: {leg}")

    return [h.to_dict() for h in hits]
