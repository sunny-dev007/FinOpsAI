"""
FinOps chat — intent-aware MCP tool routing (zero LLM cost).

Selects the minimum retrieval legs needed for a user question so chat stays
fast and avoids firing all four MCP tools on every turn.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from agentic.planner.models import RequestClassification

# Query pattern labels (shown in UI tool trace header)
PATTERN_COST = "cost_analysis"
PATTERN_UTIL = "utilization"
PATTERN_INVENTORY = "inventory_sql"
PATTERN_SECURITY = "security_compliance"
PATTERN_GRAPH = "relationship_graph"
PATTERN_EXECUTIVE = "executive_summary"
PATTERN_GENERAL = "general_finops"

_COST_RE = re.compile(
    r"\b(cost|spend|billing|budget|driver|expensive|cheapest|savings|finops|inr|usd|rupee|waste)\b",
    re.I,
)
_UTIL_RE = re.compile(
    r"\b(idle|underutil|utilization|utilisation|cpu|memory|performance|metric|slow|scale down)\b",
    re.I,
)
_INV_RE = re.compile(
    r"\b(how many|count|list all|inventory|resource types|total resources)\b",
    re.I,
)
_SEC_RE = re.compile(
    r"\b(security|compliance|vulnerability|nsg|firewall|advisor|risk|exposure)\b",
    re.I,
)
_GRAPH_RE = re.compile(
    r"\b(depend|relationship|connected|topology|graph|depends on|upstream|downstream)\b",
    re.I,
)
_EXEC_RE = re.compile(
    r"\b(executive|summary|overview|brief|leadership|stakeholder|board)\b",
    re.I,
)


@dataclass
class ChatRoutePlan:
    """Resolved MCP retrieval strategy for one chat turn."""
    legs: dict[str, bool] = field(default_factory=lambda: {
        "vector": True, "keyword": False, "sql": True, "graph": False,
    })
    rerank: bool = False
    top_k: int = 10
    max_context_tokens: int = 4000
    query_pattern: str = PATTERN_GENERAL
    route_reason: str = ""
    subqueries: int = 0

    def enabled_legs(self) -> list[str]:
        return [k for k, v in self.legs.items() if v]


def route_chat_query(query: str, classification: RequestClassification) -> ChatRoutePlan:
    """
    Pick retrieval legs from query text + classification — no LLM call.

    Design goals:
      - Cost questions → vector + SQL (structured billing rows)
      - Utilization → vector only (signals live in markdown chunks)
      - Inventory counts → SQL only (fast, precise)
      - Security → vector + keyword + SQL
      - Relationships → vector + graph
      - Default finops → vector + SQL (skip keyword/graph for latency)
    """
    q = (query or "").strip()
    domain = classification.domain or "finops"

    if _INV_RE.search(q):
        return ChatRoutePlan(
            legs={"vector": False, "keyword": False, "sql": True, "graph": False},
            rerank=False,
            top_k=6,
            max_context_tokens=3200,
            query_pattern=PATTERN_INVENTORY,
            route_reason="Inventory/count query → SQL structured search only",
        )

    if _UTIL_RE.search(q):
        return ChatRoutePlan(
            legs={"vector": True, "keyword": False, "sql": False, "graph": False},
            rerank=False,
            top_k=10,
            max_context_tokens=3600,
            query_pattern=PATTERN_UTIL,
            route_reason="Utilization/idle query → Qdrant vector (scan signals)",
        )

    if _COST_RE.search(q) or domain == "finops":
        if _COST_RE.search(q):
            return ChatRoutePlan(
                legs={"vector": True, "keyword": False, "sql": True, "graph": False},
                rerank=False,
                top_k=12,
                max_context_tokens=4200,
                query_pattern=PATTERN_COST,
                route_reason="Cost/spend query → vector + SQL billing data",
            )

    if _GRAPH_RE.search(q) or domain in {"architecture", "devops"} and _GRAPH_RE.search(q):
        return ChatRoutePlan(
            legs={"vector": True, "keyword": False, "sql": False, "graph": True},
            rerank=False,
            top_k=10,
            max_context_tokens=4000,
            query_pattern=PATTERN_GRAPH,
            route_reason="Relationship query → vector + knowledge graph",
        )

    if _SEC_RE.search(q) or domain in {"security", "compliance", "governance"}:
        return ChatRoutePlan(
            legs={"vector": True, "keyword": True, "sql": True, "graph": False},
            rerank=False,
            top_k=10,
            max_context_tokens=4000,
            query_pattern=PATTERN_SECURITY,
            route_reason="Security/compliance → vector + keyword + SQL",
        )

    if _EXEC_RE.search(q) or domain == "executive":
        return ChatRoutePlan(
            legs={"vector": True, "keyword": False, "sql": True, "graph": False},
            rerank=False,
            top_k=12,
            max_context_tokens=4500,
            query_pattern=PATTERN_EXECUTIVE,
            route_reason="Executive summary → vector + SQL aggregates",
        )

    return ChatRoutePlan(
        legs={"vector": True, "keyword": False, "sql": True, "graph": False},
        rerank=False,
        top_k=10,
        max_context_tokens=4000,
        query_pattern=PATTERN_GENERAL,
        route_reason="General FinOps → vector + SQL (fast default)",
    )


_ANALYTICAL_PATTERNS = (_COST_RE, _UTIL_RE, _EXEC_RE, _SEC_RE, _GRAPH_RE)

_RECOMMEND_RE = re.compile(
    r"\b("
    r"optimi[sz]e|optimisation|optimization|recommend|suggestion|action|"
    r"what should|how (can|do) i|how to|reduce|save|cut|eliminate|delete|"
    r"rightsiz|resize|downsize|remediat|fix|improve|next step|quick win|"
    r"advisor|waste|idle.*(delete|remove|stop)|cost.?saving"
    r")\b",
    re.I,
)


def is_recommendation_query(query: str) -> bool:
    """True when the user explicitly wants optimization advice, not just data."""
    q = (query or "").strip()
    if not q:
        return False
    # Pure data questions — never treat as recommendation even if 'driver' appears
    if _COST_RE.search(q) and not _RECOMMEND_RE.search(q):
        if re.search(r"\b(top|breakdown|show|list|what are|how much|driver|spend|cost)\b", q, re.I):
            return False
    return bool(_RECOMMEND_RE.search(q))


_STOPWORDS = frozenset(
    {
        "a", "an", "the", "in", "on", "at", "to", "for", "of", "and", "or", "is", "are",
        "was", "were", "be", "been", "being", "have", "has", "had", "do", "does", "did",
        "will", "would", "could", "should", "may", "might", "must", "shall", "can", "what",
        "which", "who", "whom", "this", "that", "these", "those", "my", "your", "our", "their",
        "how", "when", "where", "why", "all", "any", "some", "top", "show", "list", "give",
        "tell", "about", "from", "with", "into", "by", "subscription", "subscriptions",
    }
)


def extract_retrieval_keywords(query: str, *, max_terms: int = 4) -> str:
    """
    Pull short SQL-friendly keywords from a natural-language chat question.
    Full sentences rarely match LIKE patterns in resource_costs / inventory.
    """
    q = (query or "").strip()
    if not q:
        return "cost"
    if _COST_RE.search(q):
        return "cost"
    if _UTIL_RE.search(q):
        return "idle"
    if _SEC_RE.search(q):
        return "advisor"
    tokens = re.findall(r"[a-zA-Z0-9][a-zA-Z0-9_-]{2,}", q)
    terms = [t for t in tokens if t.lower() not in _STOPWORDS]
    if not terms:
        return q[:40]
    return " ".join(terms[:max_terms])


def is_analytical_chat_query(query: str, query_pattern: str | None = None) -> bool:
    """
    True when the user expects charts/tables/breakdowns (higher output budget).
    Inventory/count questions stay concise to limit LLM cost.
    """
    if query_pattern == PATTERN_INVENTORY:
        return False
    q = (query or "").strip()
    if not q:
        return False
    if query_pattern in {
        PATTERN_COST,
        PATTERN_UTIL,
        PATTERN_EXECUTIVE,
        PATTERN_SECURITY,
        PATTERN_GRAPH,
    }:
        return True
    return any(p.search(q) for p in _ANALYTICAL_PATTERNS)
