"""
Recommendation scoring engine — ranks business recommendations by composite score.
"""

from __future__ import annotations

from agentic.recommendations.models import BusinessRecommendation
from agentic.recommendations.roi import estimate_payback_months

_PRIORITY_WEIGHT = {"P0": 100, "P1": 75, "P2": 50, "P3": 25}
_IMPACT_WEIGHT = {"high": 30, "medium": 15, "low": 5, "none": 0}
_COMPLEXITY_PENALTY = {"Low": 0, "Medium": 5, "High": 15}


def score_recommendation(rec: BusinessRecommendation) -> float:
    """
    Composite score in [0, 200] — higher is more actionable.

    Factors: priority, confidence, savings, impact dimensions, complexity penalty.
    """
    base = _PRIORITY_WEIGHT.get(rec.priority, 25)
    conf = rec.confidence * 40
    savings = 0.0
    if rec.estimated_monthly_savings_inr:
        savings = min(rec.estimated_monthly_savings_inr / 500, 40)
    impact = (
        _IMPACT_WEIGHT.get(rec.business_impact.business, 0)
        + _IMPACT_WEIGHT.get(rec.business_impact.cost, 0)
        + _IMPACT_WEIGHT.get(rec.business_impact.security, 0)
        + _IMPACT_WEIGHT.get(rec.business_impact.compliance, 0)
    ) / 4
    penalty = _COMPLEXITY_PENALTY.get(rec.implementation_complexity, 5)
    payback = estimate_payback_months(rec.estimated_annual_savings_inr, rec.implementation_complexity)
    payback_bonus = 10 if payback is not None and payback <= 3 else (5 if payback and payback <= 6 else 0)
    return round(max(0, base + conf + savings + impact - penalty + payback_bonus), 2)


def rank_recommendations(recs: list[BusinessRecommendation]) -> list[BusinessRecommendation]:
    """Score and sort descending."""
    for r in recs:
        r.score = score_recommendation(r)
    return sorted(recs, key=lambda x: (-x.score, x.priority, -(x.estimated_monthly_savings_inr or 0)))
