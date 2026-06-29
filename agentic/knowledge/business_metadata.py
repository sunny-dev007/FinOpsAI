"""
Business Metadata Extractor.

Turns a raw Azure resource (with tags + observed metrics + costs) into a
structured :class:`BusinessMetadata` record covering all 14 dimensions
specified by the Phase 3 brief.

Sources of truth (in priority order):
  1. Resource tags                       — authoritative when present
  2. Naming convention heuristics        — derive Environment, Application
  3. Observed telemetry                  — Criticality scoring, Risk Score
  4. Cost rollups                        — Business Impact, Estimated Savings
  5. Defaults                            — when nothing else is known

Every output field carries a numeric confidence in [0, 1] so downstream
code (and humans) can see how much to trust each value.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


# ── Canonical tag keys (case-insensitive) ─────────────────────────────────────

_TAG_ALIASES = {
    "business_domain":     ("businessdomain", "business-domain", "domain"),
    "environment":         ("environment", "env", "envname", "stage"),
    "business_unit":       ("businessunit", "business-unit", "bu"),
    "application":         ("application", "app", "appname", "service"),
    "owner":               ("owner", "ownername", "contact"),
    "department":          ("department", "dept", "team"),
    "compliance_framework":("compliance", "complianceframework", "regulation"),
    "cost_center":         ("costcenter", "cost-center", "cc"),
    "criticality":         ("criticality", "tier", "businesstier", "priority"),
}

# Environment normalisation
_ENV_PATTERNS = (
    (re.compile(r"\b(prod(uction)?|prd|live)\b", re.I), "production"),
    (re.compile(r"\b(stag(ing|e)?|stg|uat|preprod|pre-prod)\b", re.I), "staging"),
    (re.compile(r"\b(test|qa|qc)\b", re.I), "test"),
    (re.compile(r"\b(dev(elopment)?|dev1|dev2|sandbox|sbx)\b", re.I), "development"),
    (re.compile(r"\b(demo|poc|trial)\b", re.I), "demo"),
)

_CRITICALITY_ORDER = {"critical": 4, "high": 3, "medium": 2, "low": 1, "unknown": 0}


# ── Dataclasses ──────────────────────────────────────────────────────────────

@dataclass
class BusinessMetadata:
    """All 14 dimensions of business metadata. None = unknown (not zero)."""
    business_domain:        str | None = None
    environment:            str | None = None
    criticality:            str | None = None       # critical|high|medium|low|unknown
    business_unit:          str | None = None
    application:            str | None = None
    owner:                  str | None = None
    department:             str | None = None
    compliance_framework:   list[str] = field(default_factory=list)
    cost_center:            str | None = None

    # Computed scores in [0, 100]
    security_score:         int | None = None       # higher = safer
    risk_score:             int | None = None       # higher = more risky
    business_impact:        str | None = None       # high|medium|low
    estimated_monthly_inr:  float | None = None     # rolled-up cost we observed

    # Recommendation hints
    recommendation_priority:str | None = None       # P0|P1|P2|P3
    confidence_score:       float = 0.0             # average source confidence ∈ [0,1]

    # Provenance — which fields came from tags vs inference
    sources: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "business_domain":        self.business_domain,
            "environment":            self.environment,
            "criticality":            self.criticality,
            "business_unit":          self.business_unit,
            "application":            self.application,
            "owner":                  self.owner,
            "department":             self.department,
            "compliance_framework":   list(self.compliance_framework),
            "cost_center":            self.cost_center,
            "security_score":         self.security_score,
            "risk_score":             self.risk_score,
            "business_impact":        self.business_impact,
            "estimated_monthly_inr":  self.estimated_monthly_inr,
            "recommendation_priority":self.recommendation_priority,
            "confidence_score":       round(self.confidence_score, 4),
            "sources":                dict(self.sources),
        }


# ── Engine ───────────────────────────────────────────────────────────────────

class BusinessMetadataExtractor:
    """
    Extract :class:`BusinessMetadata` from one resource_inventory row
    plus optional cost + metrics + advisor context.
    """

    def extract(
        self,
        resource: dict[str, Any],
        *,
        cost_rollup_inr: float | None = None,
        signals_for_resource: list[dict[str, Any]] | None = None,
        advisor_for_resource: list[dict[str, Any]] | None = None,
    ) -> BusinessMetadata:
        md = BusinessMetadata()

        tags = self._normalise_tags(resource.get("tags"))
        name = (resource.get("name") or "").lower()
        rtype = (resource.get("resource_type") or "").lower()

        # ── 1. Tag-based fields ──────────────────────────────────────────────
        for key, aliases in _TAG_ALIASES.items():
            val = self._first_tag(tags, key, *aliases)
            if val is None:
                continue
            if key == "compliance_framework":
                md.compliance_framework = self._split_compliance(val)
            else:
                setattr(md, key, val)
            md.sources[key] = "tag"

        # ── 2. Environment heuristics from naming if not tagged ──────────────
        if not md.environment:
            for pattern, label in _ENV_PATTERNS:
                if pattern.search(name) or pattern.search(rtype):
                    md.environment = label
                    md.sources["environment"] = "name"
                    break

        # Normalise environment value to lowercase canonical form so downstream
        # inference (criticality, business_impact) is case-insensitive.
        if md.environment:
            canonical = md.environment.strip().lower()
            for pattern, label in _ENV_PATTERNS:
                if pattern.search(canonical):
                    canonical = label
                    break
            md.environment = canonical

        # ── 3. Criticality normalisation ─────────────────────────────────────
        if md.criticality:
            md.criticality = md.criticality.strip().lower()
            if md.criticality not in _CRITICALITY_ORDER:
                md.criticality = "unknown"
        else:
            # Inferred: prod = high, staging = medium, dev/test = low
            mapping = {
                "production": "high",
                "staging":    "medium",
                "test":       "low",
                "development":"low",
                "demo":       "low",
            }
            if md.environment in mapping:
                md.criticality = mapping[md.environment]
                md.sources["criticality"] = "inferred"

        # ── 4. Cost rollup ───────────────────────────────────────────────────
        if cost_rollup_inr is not None and cost_rollup_inr > 0:
            md.estimated_monthly_inr = round(float(cost_rollup_inr), 4)
            md.sources["estimated_monthly_inr"] = "costs_table"

        # ── 5. Security score ────────────────────────────────────────────────
        md.security_score, sec_sources = self._compute_security_score(
            resource=resource, advisor=advisor_for_resource or []
        )
        if sec_sources:
            md.sources["security_score"] = ",".join(sec_sources)

        # ── 6. Risk score ────────────────────────────────────────────────────
        md.risk_score, risk_sources = self._compute_risk_score(
            resource=resource,
            signals=signals_for_resource or [],
            cost_rollup_inr=cost_rollup_inr or 0.0,
        )
        if risk_sources:
            md.sources["risk_score"] = ",".join(risk_sources)

        # ── 7. Business impact (categorical) ─────────────────────────────────
        md.business_impact = self._business_impact(md, md.estimated_monthly_inr or 0.0)

        # ── 8. Recommendation priority ───────────────────────────────────────
        md.recommendation_priority = self._priority(md)

        # ── 9. Confidence aggregation ───────────────────────────────────────
        md.confidence_score = self._confidence(md.sources)

        return md

    # ── helpers ──────────────────────────────────────────────────────────────

    def _normalise_tags(self, tags: Any) -> dict[str, str]:
        if not tags:
            return {}
        if isinstance(tags, str):
            try:
                import json
                tags = json.loads(tags)
            except Exception:
                return {}
        if not isinstance(tags, dict):
            return {}
        return {k.lower(): str(v) for k, v in tags.items() if v is not None}

    def _first_tag(self, tags: dict[str, str], *keys: str) -> str | None:
        for k in keys:
            v = tags.get(k.lower())
            if v not in (None, ""):
                return v.strip()
        return None

    def _split_compliance(self, val: str) -> list[str]:
        return [p.strip().upper() for p in re.split(r"[,;|/]", val) if p.strip()]

    def _compute_security_score(
        self,
        *,
        resource: dict[str, Any],
        advisor: list[dict[str, Any]],
    ) -> tuple[int, list[str]]:
        """100 = perfectly safe, 0 = many high-impact security findings."""
        score = 100
        sources: list[str] = []

        # Penalise per security recommendation by impact
        for a in advisor:
            cat = (a.get("category") or "").lower()
            if cat != "security":
                continue
            impact = (a.get("impact") or "").lower()
            penalty = {"high": 25, "medium": 12, "low": 5}.get(impact, 8)
            score -= penalty
            sources.append("advisor")

        # Penalise resources with public IPs / open NSG rules (heuristic by tag name)
        name = (resource.get("name") or "").lower()
        if "public" in name or "external" in name:
            score -= 5
            sources.append("name-public")

        return max(0, min(100, score)), sources

    def _compute_risk_score(
        self,
        *,
        resource: dict[str, Any],
        signals: list[dict[str, Any]],
        cost_rollup_inr: float,
    ) -> tuple[int, list[str]]:
        """100 = very risky, 0 = nothing flagged."""
        score = 0
        sources: list[str] = []
        for s in signals:
            kind = (s.get("kind") or "").lower()
            if kind == "underutilised_compute":
                score += 25
                sources.append("underutil")
            elif kind == "idle_web_apps":
                score += 20
                sources.append("idle_app")
            elif kind == "zero_transaction_storage":
                score += 15
                sources.append("zero_tx")
            elif kind == "high_memory_pressure":
                score += 30
                sources.append("mem_pressure")
            elif kind == "degraded_state":
                score += 35
                sources.append("degraded")
            elif kind == "no_metrics":
                score += 10
                sources.append("no_telemetry")

        # State-based escalators
        prov = (resource.get("provisioning_state") or "").lower()
        if prov in ("failed", "canceled"):
            score += 20
            sources.append("provisioning")

        # Expensive resources amplify risk
        if cost_rollup_inr > 5000:
            score += 10
            sources.append("high_cost")

        return max(0, min(100, score)), sources

    def _business_impact(self, md: BusinessMetadata, cost: float) -> str:
        order = _CRITICALITY_ORDER.get(md.criticality or "unknown", 0)
        if order >= 3 or cost > 10000:
            return "high"
        if order >= 2 or cost > 1000:
            return "medium"
        return "low"

    def _priority(self, md: BusinessMetadata) -> str:
        risk = md.risk_score or 0
        impact = md.business_impact or "low"
        if risk >= 70 and impact == "high":
            return "P0"
        if risk >= 50 or impact == "high":
            return "P1"
        if risk >= 25 or impact == "medium":
            return "P2"
        return "P3"

    def _confidence(self, sources: dict[str, str]) -> float:
        if not sources:
            return 0.0
        WEIGHTS = {"tag": 1.0, "name": 0.5, "inferred": 0.4, "advisor": 0.7,
                   "costs_table": 0.9, "name-public": 0.4}
        total = 0.0
        count = 0
        for v in sources.values():
            for token in v.split(","):
                total += WEIGHTS.get(token.strip(), 0.5)
                count += 1
        return min(1.0, total / max(1, count))
