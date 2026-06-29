"""
Executive summary generator — board-ready rollups.
"""

from __future__ import annotations

from collections import Counter

from agentic.recommendations.models import BusinessRecommendation, ExecutiveSummary


def generate_executive_summary(
    recs: list[BusinessRecommendation],
    *,
    query: str | None = None,
) -> ExecutiveSummary:
    """Aggregate recommendations into an executive narrative."""
    by_cat: Counter[str] = Counter()
    by_prio: Counter[str] = Counter()
    total_mi = 0.0
    total_mu = 0.0
    quick_wins: list[str] = []
    risks: list[str] = []

    for r in recs:
        by_cat[r.category] += 1
        by_prio[r.priority] += 1
        if r.estimated_monthly_savings_inr:
            total_mi += r.estimated_monthly_savings_inr
        if r.estimated_monthly_savings_usd:
            total_mu += r.estimated_monthly_savings_usd
        if r.priority in ("P0", "P1") and r.implementation_complexity == "Low":
            quick_wins.append(r.title)
        if r.business_impact.security == "high" or r.priority == "P0":
            risks.append(r.title)

    total_ai = round(total_mi * 12, 2)
    total_au = round(total_mu * 12, 2)
    top = [r.title for r in recs[:5]]

    headline = _headline(len(recs), total_mi, query)
    return ExecutiveSummary(
        headline=headline,
        total_recommendations=len(recs),
        by_category=dict(by_cat),
        by_priority=dict(by_prio),
        total_monthly_savings_inr=round(total_mi, 2),
        total_annual_savings_inr=total_ai,
        total_monthly_savings_usd=round(total_mu, 2),
        total_annual_savings_usd=total_au,
        top_actions=top,
        risk_highlights=risks[:5],
        quick_wins=quick_wins[:5],
    )


def _headline(count: int, monthly_inr: float, query: str | None) -> str:
    if count == 0:
        return "No actionable recommendations identified for the current scope."
    savings = f"INR {monthly_inr:,.0f}/month potential savings" if monthly_inr > 0 else "operational improvements"
    scope = f" for '{query[:60]}'" if query else ""
    return f"{count} prioritized recommendations{scope} — {savings} across FinOps, security, and governance."
