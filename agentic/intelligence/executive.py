"""
Executive change summary generator.
"""

from __future__ import annotations

from agentic.intelligence.models import ExecutiveChangeSummary, ScanComparison
from agentic.intelligence.snapshot import ScanSnapshot


def generate_executive_change_summary(
    comparison: ScanComparison,
    *,
    baseline: ScanSnapshot | None = None,
    current: ScanSnapshot | None = None,
    lifecycle_summary: dict[str, int] | None = None,
) -> ExecutiveChangeSummary:
    """Board-ready narrative from a scan comparison."""
    s = comparison.summary
    net_resources = int(s.get("resource_count_delta") or 0)
    savings_delta = float(s.get("savings_delta_inr") or 0)

    regressions = [
        c.summary for c in comparison.resource_changes if c.change_type == "regression"
    ][:5]
    improvements = [
        c.summary for c in comparison.resource_changes if c.change_type == "improvement"
    ][:5]

    domain_headlines: dict[str, str] = {}
    for dd in comparison.domain_deltas:
        parts = []
        if dd.additions:
            parts.append(f"+{dd.additions} resources")
        if dd.removals:
            parts.append(f"-{dd.removals} resources")
        if dd.regressions:
            parts.append(f"{dd.regressions} regressions")
        if dd.improvements:
            parts.append(f"{dd.improvements} improvements")
        domain_headlines[dd.domain] = "; ".join(parts) if parts else "No material change"

    headline = _headline(
        comparison.baseline_scan_id,
        comparison.current_scan_id,
        net_resources,
        savings_delta,
        s.get("regressions", 0),
        s.get("improvements", 0),
    )

    return ExecutiveChangeSummary(
        headline=headline,
        baseline_scan_id=comparison.baseline_scan_id,
        current_scan_id=comparison.current_scan_id,
        net_resource_change=net_resources,
        net_savings_opportunity_inr=savings_delta,
        regressions=regressions,
        improvements=improvements,
        lifecycle_summary=lifecycle_summary or {},
        domain_headlines=domain_headlines,
    )


def _headline(
    baseline: str,
    current: str,
    net_resources: int,
    savings_delta: float,
    regressions: int,
    improvements: int,
) -> str:
    parts = [f"Scan {current} vs {baseline}:"]
    if net_resources > 0:
        parts.append(f"{net_resources} net new resources")
    elif net_resources < 0:
        parts.append(f"{abs(net_resources)} resources removed")
    if savings_delta > 0:
        parts.append(f"INR {savings_delta:,.0f}/mo additional savings opportunity")
    elif savings_delta < 0:
        parts.append(f"INR {abs(savings_delta):,.0f}/mo savings opportunity reduced")
    if regressions:
        parts.append(f"{regressions} regression(s) require attention")
    if improvements:
        parts.append(f"{improvements} improvement(s) detected")
    return " — ".join(parts) if len(parts) > 1 else parts[0]
