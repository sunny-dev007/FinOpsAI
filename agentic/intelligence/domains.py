"""
Domain classification helpers for the Continuous Intelligence Engine.
"""

from __future__ import annotations

from agentic.intelligence.models import DomainName

_CATEGORY_TO_DOMAIN: dict[str, DomainName] = {
    "cost": "FinOps",
    "cost_optimization": "FinOps",
    "performance": "FinOps",
    "security": "Security",
    "compliance": "Compliance",
    "operationalexcellence": "DevOps",
    "devops": "DevOps",
    "reliability": "DevOps",
    "governance": "Governance",
    "architecture": "Governance",
    "general": "Governance",
}


def classify_domain(
    *,
    category: str | None = None,
    resource_type: str | None = None,
    security_impact: str | None = None,
    cost_impact: str | None = None,
) -> DomainName:
    cat = (category or "").lower()
    if cat in _CATEGORY_TO_DOMAIN:
        return _CATEGORY_TO_DOMAIN[cat]
    if (security_impact or "").lower() == "high":
        return "Security"
    if (cost_impact or "").lower() in ("high", "medium"):
        return "FinOps"
    rtype = (resource_type or "").lower()
    if "security" in rtype or "keyvault" in rtype:
        return "Security"
    if "policy" in rtype or "blueprint" in rtype:
        return "Compliance"
    if "monitor" in rtype or "insights" in rtype:
        return "DevOps"
    return "Governance"


def all_domains() -> list[DomainName]:
    return ["FinOps", "Security", "Compliance", "DevOps", "Governance"]
