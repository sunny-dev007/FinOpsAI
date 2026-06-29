"""
Request classifier — maps user questions to enterprise domains.

Domains exposed to callers:
  FinOps | Security | Compliance | DevOps | Architecture | Business | Executive
"""

from __future__ import annotations

from agentic.knowledge.categories import lookup as category_by_slug
from agentic.knowledge.classifier import DocumentClassifier
from agentic.planner.models import (
    DOMAIN_TO_CATEGORY,
    REQUEST_DOMAINS,
    RequestClassification,
)
from agentic.retrieval.intent import detect_intent

# Slug → user-facing domain label
SLUG_TO_DOMAIN: dict[str, str] = {v: k for k, v in DOMAIN_TO_CATEGORY.items()}


def classify_request(query: str, *, domain_override: str | None = None) -> RequestClassification:
    """
    Classify a user request into a planner domain + underlying category slug.
    """
    if domain_override and domain_override in REQUEST_DOMAINS:
        cat_slug = DOMAIN_TO_CATEGORY[domain_override]
        cat = category_by_slug(cat_slug)
        intent = detect_intent(query)
        return RequestClassification(
            domain=domain_override,
            category_slug=cat_slug,
            title=cat.title if cat else domain_override.title(),
            confidence=1.0,
            secondary_domains=[],
            keywords=intent.keywords,
            resource_hints=intent.resource_hints,
            reasons=[f"domain_override={domain_override}"],
        )

    intent = detect_intent(query)
    primary_slug = intent.primary_category
    domain = SLUG_TO_DOMAIN.get(primary_slug, "architecture")
    cat = category_by_slug(primary_slug)

    secondary_domains = [
        SLUG_TO_DOMAIN[s]
        for s in intent.secondary_categories
        if s in SLUG_TO_DOMAIN and SLUG_TO_DOMAIN[s] != domain
    ][:3]

    return RequestClassification(
        domain=domain,
        category_slug=primary_slug,
        title=cat.title if cat else primary_slug.replace("_", " ").title(),
        confidence=intent.confidence,
        secondary_domains=secondary_domains,
        keywords=intent.keywords,
        resource_hints=intent.resource_hints,
        reasons=intent.reasons,
    )


def all_domains() -> list[dict[str, str]]:
    """Catalog of supported planner domains for APIs / UI."""
    out = []
    for domain, slug in DOMAIN_TO_CATEGORY.items():
        cat = category_by_slug(slug)
        out.append({
            "domain": domain,
            "category_slug": slug,
            "title": cat.title if cat else domain.title(),
            "description": cat.description if cat else "",
        })
    return out
