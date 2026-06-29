"""
Execution plan builder — constructs the task graph for a planner run.
"""

from __future__ import annotations

import uuid

from config.settings import get_settings

from agentic.planner.capabilities import select_capabilities
from agentic.planner.models import (
    DOMAIN_TO_CATEGORY,
    ExecutionPlan,
    PlanTask,
    PlannerRequest,
    RequestClassification,
)


def build_execution_plan(
    request: PlannerRequest,
    classification: RequestClassification,
) -> ExecutionPlan:
    """Generate an execution plan with explicit task dependencies."""
    s = get_settings()
    plan_id = uuid.uuid4().hex[:12]
    chat_route = None
    if getattr(request, "chat_mode", False):
        from agentic.planner.chat_routing import route_chat_query
        chat_route = route_chat_query(request.query, classification)
    caps = select_capabilities(classification, chat_route=chat_route)
    cap_map = {c.name: c.enabled for c in caps}

    sub_queries = (
        [request.query]
        if getattr(request, "chat_mode", False)
        else _build_sub_queries(request.query, classification, s)
    )

    tasks: list[PlanTask] = [
        PlanTask(
            id="classify",
            name="Classify request",
            capability="intent",
            status="complete",
            result_summary={
                "domain": classification.domain,
                "category_slug": classification.category_slug,
                "confidence": classification.confidence,
            },
        ),
        PlanTask(
            id="select_capabilities",
            name="Select capabilities",
            capability="capabilities",
            depends_on=["classify"],
            status="complete",
            result_summary={"enabled": [c.name for c in caps if c.enabled]},
        ),
    ]

    retrieve_deps = ["select_capabilities"]
    parallel_group = "retrieval"

    for leg in ("vector", "keyword", "sql", "graph"):
        if cap_map.get(leg):
            for idx, sub_q in enumerate(sub_queries):
                suffix = f"_{idx}" if len(sub_queries) > 1 else ""
                tasks.append(
                    PlanTask(
                        id=f"retrieve_{leg}{suffix}",
                        name=f"Retrieve ({leg}) — {sub_q[:40]}",
                        capability=f"retrieve_{leg}",
                        depends_on=retrieve_deps,
                        parallel_group=parallel_group,
                        params={
                            "leg": leg,
                            "sub_query": sub_q,
                            "category_slug": _category_for_subquery(classification, idx),
                        },
                    )
                )

    merge_deps = [t.id for t in tasks if t.capability.startswith("retrieve_")]
    if not merge_deps:
        merge_deps = ["select_capabilities"]

    post_chain = [
        ("merge", "merge", "Merge and deduplicate hits"),
        ("rerank", "rerank", "Cross-encoder rerank"),
        ("validate", "validate", "Evidence validation"),
        ("build_context", "build_context", "Compress + citations + prompt"),
    ]
    prev = merge_deps
    for tid, cap, name in post_chain:
        if cap == "rerank" and not cap_map.get("rerank"):
            continue
        tasks.append(
            PlanTask(
                id=tid,
                name=name,
                capability=cap,
                depends_on=list(prev),
            )
        )
        prev = [tid]

    if request.generate_answer and cap_map.get("llm_answer"):
        tasks.append(
            PlanTask(
                id="generate_answer",
                name="Generate LLM answer",
                capability="llm_answer",
                depends_on=["build_context"],
            )
        )

    return ExecutionPlan(
        plan_id=plan_id,
        query=request.query,
        classification=classification,
        capabilities=caps,
        tasks=tasks,
        sub_queries=sub_queries,
    )


def _build_sub_queries(
    query: str,
    classification: RequestClassification,
    settings,
) -> list[str]:
    """Primary query plus optional sub-queries for secondary domains."""
    queries = [query]
    if not getattr(settings, "planner_subquery_enabled", True):
        return queries
    max_sub = getattr(settings, "planner_max_subqueries", 2)
    for domain in classification.secondary_domains[:max_sub]:
        queries.append(f"{query} — focus: {domain}")
    return queries


def _category_for_subquery(classification: RequestClassification, idx: int) -> str:
    if idx == 0:
        return classification.category_slug
    if idx - 1 < len(classification.secondary_domains):
        dom = classification.secondary_domains[idx - 1]
        return DOMAIN_TO_CATEGORY.get(dom, classification.category_slug)
    return classification.category_slug
