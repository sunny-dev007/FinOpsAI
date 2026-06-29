"""
Recommendation enricher — transforms knowledge-layer records into business recommendations.
"""

from __future__ import annotations

from typing import Any, Optional

from agentic.knowledge.recommendations import EnterpriseRecommendation
from agentic.recommendations.categories import normalise_category
from agentic.recommendations.code_examples import default_references, generate_code_examples
from agentic.recommendations.models import BusinessRecommendation, ImpactAssessment
from agentic.recommendations.roi import compute_savings
from agentic.retrieval.models import RetrievalHit
from utils.logger import get_logger

log = get_logger(__name__)

_EFFORT_MAP = {"low": "Low", "medium": "Medium", "high": "High"}


def from_enterprise_rec(
    rec: EnterpriseRecommendation,
    *,
    domain_hint: str | None = None,
) -> BusinessRecommendation:
    """Upgrade Phase 3 EnterpriseRecommendation to full business object."""
    cat = normalise_category(rec.category, domain_hint=domain_hint)
    mi, mu, ai, au = compute_savings(
        rec.estimated_monthly_savings_inr,
        rec.estimated_monthly_savings_usd,
    )
    complexity = _effort_to_complexity(rec.effort)
    impact = ImpactAssessment(
        business=_norm_impact(rec.business_impact),
        cost=_norm_impact(rec.cost_impact),
        security=_norm_impact(rec.security_impact),
        compliance=_norm_impact(rec.compliance_impact),
        narrative=_impact_narrative(rec),
    )
    br = BusinessRecommendation(
        recommendation_id=rec.rec_id,
        category=cat,
        title=rec.title,
        technical_finding=rec.problem,
        business_impact=impact,
        estimated_monthly_savings_inr=mi,
        estimated_monthly_savings_usd=mu,
        estimated_annual_savings_inr=ai,
        estimated_annual_savings_usd=au,
        implementation_complexity=complexity,
        priority=_norm_priority(rec.priority),
        confidence=rec.confidence,
        prerequisites=_default_prerequisites(rec),
        implementation_steps=list(rec.implementation_steps),
        rollback_plan=list(rec.rollback_steps),
        validation_steps=_default_validation(rec),
        references=default_references(
            BusinessRecommendation(
                recommendation_id=rec.rec_id, category=cat,
                title=rec.title, technical_finding=rec.problem,
                resource_type=rec.resource_type,
            )
        ),
        resource_id=rec.resource_id,
        resource_name=rec.resource_name,
        resource_type=rec.resource_type,
        scan_id=rec.scan_id,
        source=rec.source,
        tags=list(rec.tags),
        evidence=list(rec.evidence),
    )
    br.code_examples = generate_code_examples(br)
    return br


def from_retrieval_hit(
    hit: RetrievalHit,
    *,
    domain_hint: str | None = None,
) -> Optional[BusinessRecommendation]:
    """Convert a retrieval hit (especially SQL enterprise_recommendations) to business rec."""
    meta = hit.metadata or {}
    table = meta.get("table") or meta.get("source_table")
    if table != "enterprise_recommendations" and hit.source != "sql":
        if not meta.get("priority") and not meta.get("rec_id"):
            return None

    rec_id = meta.get("rec_id") or hit.hit_id
    cat = normalise_category(
        meta.get("category") or meta.get("enterprise_category"),
        domain_hint=domain_hint,
    )
    mi_raw = meta.get("estimated_monthly_savings_inr")
    mu_raw = meta.get("estimated_monthly_savings_usd")
    try:
        mi = float(mi_raw) if mi_raw is not None else None
    except (TypeError, ValueError):
        mi = None
    try:
        mu = float(mu_raw) if mu_raw is not None else None
    except (TypeError, ValueError):
        mu = None
    mi, mu, ai, au = compute_savings(mi, mu)

    br = BusinessRecommendation(
        recommendation_id=str(rec_id),
        category=cat,
        title=hit.title or meta.get("title") or "Recommendation",
        technical_finding=hit.text,
        business_impact=ImpactAssessment(
            business=_norm_impact(meta.get("business_impact", "medium")),
            cost=_norm_impact(meta.get("cost_impact", "low")),
            security=_norm_impact(meta.get("security_impact", "low")),
            compliance=_norm_impact(meta.get("compliance_impact", "low")),
        ),
        estimated_monthly_savings_inr=mi,
        estimated_monthly_savings_usd=mu,
        estimated_annual_savings_inr=ai,
        estimated_annual_savings_usd=au,
        implementation_complexity=_effort_to_complexity(meta.get("effort", "Medium")),
        priority=_norm_priority(meta.get("priority", "P3")),
        confidence=float(meta.get("confidence", 0.6)),
        prerequisites=_default_prerequisites_from_meta(meta),
        implementation_steps=_split_steps(meta.get("implementation_steps") or hit.text),
        rollback_plan=_split_steps(meta.get("rollback_steps") or "Restore prior configuration"),
        validation_steps=_default_validation_from_meta(meta),
        resource_id=meta.get("resource_id"),
        resource_name=meta.get("resource_name"),
        resource_type=meta.get("resource_type"),
        scan_id=meta.get("scan_id"),
        source=meta.get("source") or hit.source,
        evidence=[{"kind": "retrieval_hit", "hit_id": hit.hit_id, **meta}],
    )
    br.references = default_references(br)
    br.code_examples = generate_code_examples(br)
    return br


def from_advisor_row(row: dict[str, Any], *, scan_id: str | None = None) -> BusinessRecommendation:
    """Direct path from raw Advisor SQL row."""
    from agentic.knowledge.recommendations import RecommendationBuilder
    built = RecommendationBuilder().from_advisor([row], scan_id=scan_id)
    if not built:
        raise ValueError("Could not build from advisor row")
    return from_enterprise_rec(built[0])


def _norm_impact(v: Any) -> str:
    s = str(v or "low").lower()
    return s if s in ("high", "medium", "low", "none") else "low"


def _norm_priority(v: Any) -> str:
    s = str(v or "P3").upper()
    return s if s in ("P0", "P1", "P2", "P3") else "P3"


def _effort_to_complexity(effort: str) -> str:
    return _EFFORT_MAP.get((effort or "").lower(), effort if effort in ("Low", "Medium", "High") else "Medium")


def _impact_narrative(rec: EnterpriseRecommendation) -> str:
    parts = []
    if rec.cost_impact in ("high", "medium"):
        parts.append(f"Cost exposure: {rec.cost_impact}")
    if rec.security_impact in ("high", "medium"):
        parts.append(f"Security risk: {rec.security_impact}")
    if rec.compliance_impact in ("high", "medium"):
        parts.append(f"Compliance gap: {rec.compliance_impact}")
    return "; ".join(parts) if parts else "Operational improvement opportunity"


def _default_prerequisites(rec: EnterpriseRecommendation) -> list[str]:
    out = ["Confirm resource ownership with application team"]
    if rec.resource_type and "compute" in rec.resource_type.lower():
        out.append("Schedule maintenance window for compute changes")
    if rec.category in ("security", "compliance"):
        out.append("Review change with security/compliance stakeholder")
    return out


def _default_prerequisites_from_meta(meta: dict) -> list[str]:
    return _default_prerequisites(
        EnterpriseRecommendation(
            rec_id="x", source="x", title="x", problem="x",
            resource_type=meta.get("resource_type"),
            category=meta.get("category", "general"),
        )
    )


def _default_validation(rec: EnterpriseRecommendation) -> list[str]:
    steps = ["Verify resource state in Azure portal post-change"]
    if rec.estimated_monthly_savings_inr:
        steps.append("Re-run cost analysis after 30 days to confirm savings")
    if rec.category in ("security", "compliance"):
        steps.append("Run security baseline scan to confirm remediation")
    return steps


def _default_validation_from_meta(meta: dict) -> list[str]:
    return _default_validation(
        EnterpriseRecommendation(
            rec_id="x", source="x", title="x", problem="x",
            category=meta.get("category", "general"),
            estimated_monthly_savings_inr=meta.get("estimated_monthly_savings_inr"),
        )
    )


def _split_steps(text: str | list) -> list[str]:
    if isinstance(text, list):
        return [str(t) for t in text if t]
    from agentic.knowledge.recommendations import RecommendationBuilder
    return RecommendationBuilder._split_steps(str(text))
