"""
Context-aware follow-up questions for FinOps chat (zero LLM cost).

Replaces static italic boilerplate in AI responses with dynamic chips in the UI.
"""

from __future__ import annotations

import re
from typing import Any

from agentic.planner.chat_routing import (
    PATTERN_COST,
    PATTERN_INVENTORY,
    PATTERN_UTIL,
    is_recommendation_query,
)

_BOILERPLATE_RE = re.compile(
    r"^\s*\*?\s*Would you like optimization recommendations.*?\*?\s*$",
    re.I | re.M,
)
_BOLD_RE = re.compile(r"\*\*([^*]{2,64})\*\*")
_MONEY_RE = re.compile(r"^[₹$]|^\d")


def strip_static_followup_boilerplate(text: str) -> str:
    """Remove legacy static italic follow-up lines from model output."""
    if not text:
        return text
    cleaned = _BOILERPLATE_RE.sub("", text)
    return re.sub(r"\n{3,}", "\n\n", cleaned).strip()


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        key = item.strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(item.strip())
    return out


def _similar_to_query(question: str, user_query: str) -> bool:
    q = question.lower()
    u = user_query.lower()
    if q == u:
        return True
    if len(u) > 12 and u in q:
        return True
    if len(q) > 12 and q in u:
        return True
    return False


def _resource_names(text: str, bundle: dict[str, Any] | None) -> list[str]:
    names: list[str] = []
    for row in (bundle or {}).get("costs_by_resource") or []:
        n = (row.get("resource_name") or "").strip()
        if n:
            names.append(n)
    for row in (bundle or {}).get("idle_web_apps") or []:
        n = (row.get("name") or row.get("resource_name") or "").strip()
        if n:
            names.append(n)
    for match in _BOLD_RE.finditer(text or ""):
        cand = match.group(1).strip()
        if _MONEY_RE.match(cand) or "%" in cand:
            continue
        if len(cand.split()) > 6:
            continue
        names.append(cand)
    return _dedupe(names)[:5]


def _top_rg(bundle: dict[str, Any] | None) -> str | None:
    rows = (bundle or {}).get("costs_by_resource_group") or []
    if rows:
        return (rows[0].get("resource_group") or "").strip() or None
    rgs = (bundle or {}).get("resource_groups") or []
    if rgs:
        return (rgs[0].get("name") or "").strip() or None
    return None


def _detect_pattern(user_query: str) -> str:
    q = (user_query or "").lower()
    if re.search(PATTERN_UTIL, q):
        return PATTERN_UTIL
    if re.search(PATTERN_INVENTORY, q):
        return PATTERN_INVENTORY
    if re.search(PATTERN_COST, q):
        return PATTERN_COST
    return "general"


def suggest_followup_questions(
    user_query: str,
    assistant_text: str,
    scan_bundle: dict[str, Any] | None = None,
    *,
    query_pattern: str | None = None,
    wants_recommendations: bool | None = None,
    max_questions: int = 3,
) -> list[str]:
    """
    Build 2–3 follow-up questions from the user turn, assistant answer, and scan snapshot.
    """
    user_query = (user_query or "").strip()
    text = strip_static_followup_boilerplate(assistant_text or "")
    pattern = query_pattern or _detect_pattern(user_query)
    wants_rec = (
        wants_recommendations
        if wants_recommendations is not None
        else is_recommendation_query(user_query)
    )
    resources = _resource_names(text, scan_bundle)
    top = resources[0] if resources else None
    second = resources[1] if len(resources) > 1 else None
    top_rg = _top_rg(scan_bundle)
    idle = (scan_bundle or {}).get("idle_web_apps") or []
    idle_count = len(idle)

    candidates: list[str] = []

    if wants_rec:
        if top:
            candidates.append(f"What is the estimated monthly savings if we optimize **{top}**?")
        candidates.append("Which advisor recommendation should we prioritize first?")
        if top_rg:
            candidates.append(f"Show a cost vs utilization view for resources in **{top_rg}**.")
    elif pattern == PATTERN_COST:
        if top:
            candidates.append(f"How can I optimize spend on **{top}**?")
            candidates.append(f"Show utilization and idle signals for **{top}**.")
        if second and top:
            candidates.append(f"Compare **{top}** vs **{second}** — cost and usage drivers.")
        if top_rg:
            candidates.append(f"Break down spend by service type in **{top_rg}**.")
        candidates.append("Which resource group has the highest cost concentration?")
    elif pattern == PATTERN_UTIL:
        if idle_count:
            candidates.append(
                f"Which {idle_count} idle web app{'s' if idle_count != 1 else ''} "
                "are safe to stop or delete?"
            )
        if top:
            candidates.append(f"What is the monthly cost impact of **{top}**?")
        candidates.append("Show underutilized compute and database resources.")
    elif pattern == PATTERN_INVENTORY:
        candidates.append("Which resource types contribute the most to total spend?")
        if top_rg:
            candidates.append(f"List the highest-cost resources in **{top_rg}**.")
        candidates.append("What are the top cost drivers in this subscription?")
    else:
        if top:
            candidates.append(f"Tell me more about cost and usage for **{top}**.")
        candidates.append("What are the top cost drivers in this subscription?")
        candidates.append("Show me idle or underutilized resources.")

    if "resource group" in user_query.lower() and top_rg and not wants_rec:
        candidates.insert(0, f"Would you like optimization recommendations for **{top_rg}**?")

    if top and not wants_rec and pattern == PATTERN_COST:
        candidates.append(f"Would you like optimization recommendations for **{top}**?")

    filtered: list[str] = []
    for q in _dedupe(candidates):
        plain = q.replace("**", "")
        if _similar_to_query(plain, user_query):
            continue
        filtered.append(plain)
        if len(filtered) >= max_questions:
            break

    return filtered
