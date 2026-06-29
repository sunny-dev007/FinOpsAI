"""
Capability selection — which retrieval legs to invoke per domain.
"""

from __future__ import annotations

from typing import Any

from config.settings import get_settings

from agentic.planner.models import CapabilityRequirement, RequestClassification


# Default leg matrix per domain (before settings overrides)
_DOMAIN_LEGS: dict[str, dict[str, bool]] = {
    "finops":       {"vector": True, "keyword": True, "sql": True, "graph": True},
    "security":     {"vector": True, "keyword": True, "sql": True, "graph": True},
    "compliance":   {"vector": True, "keyword": True, "sql": True, "graph": False},
    "devops":       {"vector": True, "keyword": True, "sql": True, "graph": True},
    "architecture": {"vector": True, "keyword": True, "sql": True, "graph": True},
    "business":     {"vector": True, "keyword": True, "sql": True, "graph": False},
    "executive":    {"vector": True, "keyword": True, "sql": True, "graph": False},
    "performance":  {"vector": True, "keyword": False, "sql": True, "graph": True},
    "governance":   {"vector": True, "keyword": True, "sql": True, "graph": False},
}


def select_capabilities(
    classification: RequestClassification,
    *,
    chat_route: Any | None = None,
) -> list[CapabilityRequirement]:
    """Decide which internal retrieval capabilities are required."""
    s = get_settings()
    if chat_route is not None:
        matrix = dict(chat_route.legs)
        force_rerank = chat_route.rerank
    else:
        matrix = dict(_DOMAIN_LEGS.get(classification.domain, _DOMAIN_LEGS["architecture"]))
        force_rerank = True

    caps: list[CapabilityRequirement] = []

    def _leg(name: str, setting_flag: bool, matrix_default: bool) -> None:
        want = matrix_default and setting_flag
        reason = "" if want else f"{name} disabled by settings or routing"
        caps.append(CapabilityRequirement(name=name, enabled=want, reason=reason))

    _leg("vector", True, matrix.get("vector", True))
    _leg("keyword", s.retrieval_keyword_enabled, matrix.get("keyword", True))
    _leg("sql", s.retrieval_sql_enabled, matrix.get("sql", True))
    _leg("graph", s.retrieval_graph_enabled, matrix.get("graph", True))
    _leg("rerank", s.retrieval_rerank_enabled, force_rerank)
    _leg("compress", True, True)
    _leg(
        "llm_answer",
        s.retrieval_generate_answer_enabled,
        False,
    )

    return caps
