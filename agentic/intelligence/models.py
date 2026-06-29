"""
Continuous Intelligence Engine — domain and lifecycle models.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

DomainName = Literal["FinOps", "Security", "Compliance", "DevOps", "Governance"]
ChangeType = Literal["addition", "removal", "regression", "improvement", "unchanged"]
LifecycleStatus = Literal["new", "accepted", "implemented", "resolved", "regressed"]


@dataclass
class DomainMetrics:
    """Aggregated metrics for one domain in a scan snapshot."""
    domain: DomainName
    resource_count: int = 0
    recommendation_count: int = 0
    high_priority_count: int = 0
    estimated_monthly_savings_inr: float = 0.0
    risk_score_avg: float = 0.0
    security_score_avg: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ScanSnapshot:
    """Historical aggregate snapshot for one scan_id."""
    scan_id: str
    captured_at: str
    resource_count: int = 0
    recommendation_count: int = 0
    total_monthly_savings_inr: float = 0.0
    total_monthly_cost_inr: float = 0.0
    domains: list[DomainMetrics] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "scan_id": self.scan_id,
            "captured_at": self.captured_at,
            "resource_count": self.resource_count,
            "recommendation_count": self.recommendation_count,
            "total_monthly_savings_inr": round(self.total_monthly_savings_inr, 2),
            "total_monthly_cost_inr": round(self.total_monthly_cost_inr, 2),
            "domains": [d.to_dict() for d in self.domains],
            "metadata": self.metadata,
        }


@dataclass
class ResourceChange:
    """One resource-level change between scans."""
    resource_id: str
    resource_name: str | None
    resource_type: str | None
    change_type: ChangeType
    domain: DomainName
    summary: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class DomainDelta:
    """Domain-scoped delta between two scans."""
    domain: DomainName
    additions: int = 0
    removals: int = 0
    regressions: int = 0
    improvements: int = 0
    savings_delta_inr: float = 0.0
    cost_delta_inr: float = 0.0
    recommendation_delta: int = 0
    highlights: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["savings_delta_inr"] = round(self.savings_delta_inr, 2)
        d["cost_delta_inr"] = round(self.cost_delta_inr, 2)
        return d


@dataclass
class ScanComparison:
    """Full comparison between baseline and current scan."""
    baseline_scan_id: str
    current_scan_id: str
    resource_changes: list[ResourceChange] = field(default_factory=list)
    domain_deltas: list[DomainDelta] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "baseline_scan_id": self.baseline_scan_id,
            "current_scan_id": self.current_scan_id,
            "resource_changes": [c.to_dict() for c in self.resource_changes],
            "domain_deltas": [d.to_dict() for d in self.domain_deltas],
            "summary": self.summary,
        }


@dataclass
class TrendPoint:
    """One point in a time-series trend."""
    scan_id: str
    captured_at: str
    resource_count: int
    recommendation_count: int
    total_monthly_savings_inr: float
    total_monthly_cost_inr: float
    domains: dict[str, dict[str, Any]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "scan_id": self.scan_id,
            "captured_at": self.captured_at,
            "resource_count": self.resource_count,
            "recommendation_count": self.recommendation_count,
            "total_monthly_savings_inr": round(self.total_monthly_savings_inr, 2),
            "total_monthly_cost_inr": round(self.total_monthly_cost_inr, 2),
            "domains": self.domains,
        }


@dataclass
class TrendAnalytics:
    """Trend rollup across multiple scans."""
    points: list[TrendPoint] = field(default_factory=list)
    direction: dict[str, str] = field(default_factory=dict)
    insights: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "points": [p.to_dict() for p in self.points],
            "direction": self.direction,
            "insights": self.insights,
        }


@dataclass
class LifecycleEvent:
    rec_id: str
    scan_id: str
    status: LifecycleStatus
    title: str = ""
    previous_status: LifecycleStatus | None = None
    detected_at: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ExecutiveChangeSummary:
    headline: str
    baseline_scan_id: str
    current_scan_id: str
    net_resource_change: int
    net_savings_opportunity_inr: float
    regressions: list[str]
    improvements: list[str]
    lifecycle_summary: dict[str, int]
    domain_headlines: dict[str, str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "headline": self.headline,
            "baseline_scan_id": self.baseline_scan_id,
            "current_scan_id": self.current_scan_id,
            "net_resource_change": self.net_resource_change,
            "net_savings_opportunity_inr": round(self.net_savings_opportunity_inr, 2),
            "regressions": self.regressions,
            "improvements": self.improvements,
            "lifecycle_summary": self.lifecycle_summary,
            "domain_headlines": self.domain_headlines,
        }


@dataclass
class IntelligenceRequest:
    baseline_scan_id: str | None = None
    current_scan_id: str | None = None
    scan_id: str | None = None
    limit: int = 12

    @classmethod
    def from_body(cls, body: dict[str, Any] | None) -> IntelligenceRequest:
        body = body or {}
        return cls(
            baseline_scan_id=body.get("baseline_scan_id"),
            current_scan_id=body.get("current_scan_id"),
            scan_id=body.get("scan_id"),
            limit=int(body.get("limit") or 12),
        )
