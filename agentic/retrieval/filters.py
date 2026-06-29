"""
Metadata filter builder — merges explicit request filters with detected intent.
"""

from __future__ import annotations

from agentic.retrieval.models import QueryIntent, RetrievalFilters, RetrievalRequest


def build_filters(request: RetrievalRequest, intent: QueryIntent) -> RetrievalFilters:
    """Combine request overrides with intent-derived defaults."""
    enterprise = request.enterprise_category or intent.primary_category
    signal = request.signal_category
    if not signal and intent.primary_category == "cost_optimization":
        signal = "cost"
    elif not signal and intent.primary_category in {"security", "compliance"}:
        signal = "compliance_security"
    elif not signal and intent.primary_category == "performance":
        signal = "utilization"

    return RetrievalFilters(
        scan_id=request.scan_id,
        subscription_ids=list(request.subscription_ids),
        resource_types=list(request.resource_types),
        billing_months=list(request.billing_months),
        signal_category=signal,
        enterprise_category=enterprise,
        priority=request.priority,
    )
