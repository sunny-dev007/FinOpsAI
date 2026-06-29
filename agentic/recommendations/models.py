"""
Enterprise Recommendation Engine — business-ready recommendation models.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal, Optional

RecommendationCategory = Literal[
    "FinOps", "Security", "Compliance", "DevOps", "Governance"
]
ImpactLevel = Literal["high", "medium", "low", "none"]
ComplexityLevel = Literal["Low", "Medium", "High"]
PriorityLevel = Literal["P0", "P1", "P2", "P3"]


@dataclass
class ImpactAssessment:
    """Structured impact across business dimensions."""
    business: ImpactLevel = "low"
    cost: ImpactLevel = "low"
    security: ImpactLevel = "low"
    compliance: ImpactLevel = "low"
    narrative: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class CodeExamples:
    """Optional IaC and automation snippets."""
    terraform_bicep: Optional[str] = None
    azure_cli: Optional[str] = None
    powershell: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v}


@dataclass
class BusinessRecommendation:
    """
    Full business-ready recommendation — transforms technical findings into
    executive-actionable guidance.
    """
    recommendation_id: str
    category: RecommendationCategory
    title: str
    technical_finding: str

    business_impact: ImpactAssessment = field(default_factory=ImpactAssessment)
    estimated_monthly_savings_inr: Optional[float] = None
    estimated_monthly_savings_usd: Optional[float] = None
    estimated_annual_savings_inr: Optional[float] = None
    estimated_annual_savings_usd: Optional[float] = None

    implementation_complexity: ComplexityLevel = "Medium"
    priority: PriorityLevel = "P3"
    confidence: float = 0.5

    prerequisites: list[str] = field(default_factory=list)
    implementation_steps: list[str] = field(default_factory=list)
    rollback_plan: list[str] = field(default_factory=list)
    validation_steps: list[str] = field(default_factory=list)
    references: list[str] = field(default_factory=list)
    code_examples: CodeExamples = field(default_factory=CodeExamples)

    # Provenance
    resource_id: Optional[str] = None
    resource_name: Optional[str] = None
    resource_type: Optional[str] = None
    scan_id: Optional[str] = None
    source: str = "engine"
    score: float = 0.0
    tags: list[str] = field(default_factory=list)
    evidence: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "recommendation_id": self.recommendation_id,
            "category": self.category,
            "title": self.title,
            "technical_finding": self.technical_finding,
            "business_impact": self.business_impact.to_dict(),
            "cost_impact": self.business_impact.cost,
            "security_impact": self.business_impact.security,
            "compliance_impact": self.business_impact.compliance,
            "estimated_monthly_savings_inr": self.estimated_monthly_savings_inr,
            "estimated_monthly_savings_usd": self.estimated_monthly_savings_usd,
            "estimated_annual_savings_inr": self.estimated_annual_savings_inr,
            "estimated_annual_savings_usd": self.estimated_annual_savings_usd,
            "implementation_complexity": self.implementation_complexity,
            "priority": self.priority,
            "confidence": round(self.confidence, 4),
            "prerequisites": list(self.prerequisites),
            "implementation_steps": list(self.implementation_steps),
            "rollback_plan": list(self.rollback_plan),
            "validation_steps": list(self.validation_steps),
            "references": list(self.references),
            "code_examples": self.code_examples.to_dict(),
            "resource_id": self.resource_id,
            "resource_name": self.resource_name,
            "resource_type": self.resource_type,
            "scan_id": self.scan_id,
            "source": self.source,
            "score": round(self.score, 2),
            "tags": list(self.tags),
            "evidence": list(self.evidence),
        }


@dataclass
class RecommendationRequest:
    """Input for the recommendation engine pipeline."""
    query: Optional[str] = None
    scan_id: Optional[str] = None
    subscription_ids: list[str] = field(default_factory=list)
    category: Optional[str] = None
    priority: Optional[str] = None
    limit: int = 50
    min_confidence: float = 0.0
    include_executive_summary: bool = True
    hits: list[Any] = field(default_factory=list)

    @classmethod
    def from_body(cls, body: dict[str, Any] | None) -> RecommendationRequest:
        body = body or {}
        return cls(
            query=(body.get("query") or "").strip() or None,
            scan_id=body.get("scan_id"),
            subscription_ids=list(body.get("subscription_ids") or []),
            category=body.get("category"),
            priority=body.get("priority"),
            limit=int(body.get("limit") or 50),
            min_confidence=float(body.get("min_confidence") or 0.0),
            include_executive_summary=bool(body.get("include_executive_summary", True)),
        )


@dataclass
class ExecutiveSummary:
    """Board-ready rollup of recommendations."""
    headline: str
    total_recommendations: int
    by_category: dict[str, int]
    by_priority: dict[str, int]
    total_monthly_savings_inr: float
    total_annual_savings_inr: float
    total_monthly_savings_usd: float
    total_annual_savings_usd: float
    top_actions: list[str]
    risk_highlights: list[str]
    quick_wins: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RecommendationResult:
    """Pipeline output."""
    recommendations: list[BusinessRecommendation] = field(default_factory=list)
    executive_summary: Optional[ExecutiveSummary] = None
    metrics: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "recommendations": [r.to_dict() for r in self.recommendations],
            "executive_summary": (
                self.executive_summary.to_dict() if self.executive_summary else None
            ),
            "metrics": self.metrics,
            "warnings": self.warnings,
        }
