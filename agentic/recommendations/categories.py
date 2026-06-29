"""
Category normalisation — maps knowledge/Advisor slugs to business categories.
"""

from __future__ import annotations

from agentic.recommendations.models import RecommendationCategory

_SLUG_TO_BUSINESS: dict[str, RecommendationCategory] = {
    "cost": "FinOps",
    "cost_optimization": "FinOps",
    "finops": "FinOps",
    "performance": "FinOps",
    "security": "Security",
    "compliance": "Compliance",
    "operationalexcellence": "DevOps",
    "devops": "DevOps",
    "reliability": "DevOps",
    "governance": "Governance",
    "architecture": "Governance",
    "general": "Governance",
    "executive_summary": "FinOps",
    "business": "Governance",
}


def normalise_category(raw: str | None, *, domain_hint: str | None = None) -> RecommendationCategory:
    """Map any upstream category slug to a business category."""
    if domain_hint:
        dom = domain_hint.strip().lower()
        if dom in _SLUG_TO_BUSINESS:
            return _SLUG_TO_BUSINESS[dom]
        if dom == "executive":
            return "FinOps"
    key = (raw or "").strip().lower()
    return _SLUG_TO_BUSINESS.get(key, "Governance")


def all_categories() -> list[str]:
    return ["FinOps", "Security", "Compliance", "DevOps", "Governance"]
