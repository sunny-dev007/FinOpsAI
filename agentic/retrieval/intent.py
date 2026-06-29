"""
Intent detection — rule-based classification of the user question.

Uses the Phase 3 DocumentClassifier (zero LLM cost) plus lightweight regex
for Azure resource-id hints.
"""

from __future__ import annotations

import re

from agentic.knowledge.classifier import DocumentClassifier
from agentic.retrieval.models import QueryIntent

_RESOURCE_ID_RE = re.compile(
    r"/subscriptions/[0-9a-fA-F-]{36}/resourceGroups/[^\s/]+/providers/[^\s]+",
    re.IGNORECASE,
)
_RESOURCE_NAME_RE = re.compile(r"\b[a-z][a-z0-9-]{2,48}\b", re.IGNORECASE)

_COST_KW = frozenset({"cost", "spend", "billing", "savings", "inr", "usd", "budget", "waste"})
_SECURITY_KW = frozenset({"security", "nsg", "firewall", "vulnerability", "exposure", "compliance"})
_UTIL_KW = frozenset({"cpu", "memory", "utilization", "idle", "underutil", "performance", "metric"})


def detect_intent(query: str) -> QueryIntent:
    """Classify query intent and extract resource hints."""
    q = (query or "").strip()
    classifier = DocumentClassifier()
    cls = classifier.classify(text=q, title="User Query")

    resource_ids = _RESOURCE_ID_RE.findall(q)
    name_hints = [
        m.group(0) for m in _RESOURCE_NAME_RE.finditer(q)
        if m.group(0).lower() not in _COST_KW | _SECURITY_KW | _UTIL_KW
    ][:5]

    keywords: list[str] = []
    lower = q.lower()
    for kw in _COST_KW | _SECURITY_KW | _UTIL_KW:
        if kw in lower:
            keywords.append(kw)

    reasons = list(cls.reasons[:5])
    if resource_ids:
        reasons.append(f"resource_id_hints={len(resource_ids)}")

    return QueryIntent(
        primary_category=cls.primary,
        secondary_categories=list(cls.secondary),
        confidence=cls.confidence,
        keywords=sorted(set(keywords)),
        resource_hints=(resource_ids + name_hints)[:8],
        reasons=reasons,
    )
