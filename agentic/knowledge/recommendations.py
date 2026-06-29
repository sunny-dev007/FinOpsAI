"""
Recommendation Knowledge Builder.

Unifies three upstream sources of recommendations into a single structured
:class:`EnterpriseRecommendation` record:

  1. Phase 2 pre-computed signals  (`azure_signals_latest.json`)
  2. Azure Advisor                 (`resource_recommendations` table)
  3. AI deep analysis              (`azure_ai_analysis_latest.json`)

Every output record carries the 11 dimensions required by the Phase 3 brief:
  problem · business_impact · technical_impact · cost_impact · security_impact ·
  compliance_impact · implementation_steps · rollback_steps · estimated_savings ·
  priority · evidence
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any, Iterable


# ── Public dataclass ─────────────────────────────────────────────────────────

@dataclass
class EnterpriseRecommendation:
    """One actionable recommendation with full enterprise context."""
    rec_id: str                                   # stable across re-ingests
    source: str                                   # 'signal' | 'advisor' | 'ai_analyst'
    title: str
    problem: str
    resource_id: str | None = None
    resource_name: str | None = None
    resource_type: str | None = None

    business_impact:        str = "low"           # high | medium | low
    technical_impact:       str = "low"
    cost_impact:            str = "low"
    security_impact:        str = "low"
    compliance_impact:      str = "low"

    implementation_steps:   list[str] = field(default_factory=list)
    rollback_steps:         list[str] = field(default_factory=list)

    estimated_monthly_savings_inr: float | None = None
    estimated_monthly_savings_usd: float | None = None

    priority:               str = "P3"            # P0 | P1 | P2 | P3
    category:               str = "general"
    confidence:             float = 0.5           # [0,1]
    effort:                 str = "Medium"        # Low | Medium | High
    timeline:               str = "This Quarter"  # This Week | This Month | This Quarter

    evidence:               list[dict[str, Any]] = field(default_factory=list)
    scan_id:                str | None = None
    tags:                   list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "rec_id":                          self.rec_id,
            "source":                          self.source,
            "title":                           self.title,
            "problem":                         self.problem,
            "resource_id":                     self.resource_id,
            "resource_name":                   self.resource_name,
            "resource_type":                   self.resource_type,
            "business_impact":                 self.business_impact,
            "technical_impact":                self.technical_impact,
            "cost_impact":                     self.cost_impact,
            "security_impact":                 self.security_impact,
            "compliance_impact":               self.compliance_impact,
            "implementation_steps":            list(self.implementation_steps),
            "rollback_steps":                  list(self.rollback_steps),
            "estimated_monthly_savings_inr":   self.estimated_monthly_savings_inr,
            "estimated_monthly_savings_usd":   self.estimated_monthly_savings_usd,
            "priority":                        self.priority,
            "category":                        self.category,
            "confidence":                      round(self.confidence, 4),
            "effort":                          self.effort,
            "timeline":                        self.timeline,
            "evidence":                        list(self.evidence),
            "scan_id":                         self.scan_id,
            "tags":                            list(self.tags),
        }


# ── Builder ──────────────────────────────────────────────────────────────────

class RecommendationBuilder:
    """
    Convert raw inputs into normalised :class:`EnterpriseRecommendation` objects.

    Stateless — every method is pure. Persist with
    :class:`agentic.knowledge.store.KnowledgeStore` separately.
    """

    # ─────────── 1. From Phase 2 signals ──────────────────────────────────

    def from_signals(
        self,
        signals: dict[str, list[dict[str, Any]]],
        *,
        scan_id: str | None = None,
    ) -> list[EnterpriseRecommendation]:
        """
        Convert `azure_signals_latest.json` payload (the signals dict, e.g.
        ``{"underutilised_compute":[...], "idle_web_apps":[...]}``) into
        structured recommendations.
        """
        out: list[EnterpriseRecommendation] = []

        for item in signals.get("underutilised_compute", []) or []:
            out.append(self._underutilised_compute(item, scan_id))

        for item in signals.get("idle_web_apps", []) or []:
            out.append(self._idle_web_app(item, scan_id))

        for item in signals.get("zero_transaction_storage", []) or []:
            out.append(self._zero_tx_storage(item, scan_id))

        for item in signals.get("high_memory_pressure", []) or []:
            out.append(self._high_memory(item, scan_id))

        for item in signals.get("degraded_state", []) or []:
            out.append(self._degraded(item, scan_id))

        return out

    # ─────────── 2. From Azure Advisor rows ───────────────────────────────

    def from_advisor(
        self,
        advisor_rows: Iterable[dict[str, Any]],
        *,
        scan_id: str | None = None,
    ) -> list[EnterpriseRecommendation]:
        out: list[EnterpriseRecommendation] = []
        for a in advisor_rows:
            cat = (a.get("category") or "").lower()
            impact_label = (a.get("impact") or "low").lower()
            rec = EnterpriseRecommendation(
                rec_id=self._stable_id("advisor", a.get("recommendation_id") or ""),
                source="advisor",
                title=(a.get("short_description") or a.get("problem") or "Azure Advisor recommendation")[:200],
                problem=a.get("problem") or a.get("short_description") or "",
                resource_id=a.get("resource_id"),
                resource_name=a.get("resource_name"),
                resource_type=a.get("resource_type"),
                category=cat or "general",
                implementation_steps=self._split_steps(a.get("solution") or ""),
                rollback_steps=["Reverse the changes via Azure portal or `az` CLI",
                                "Restore prior SKU / config from change log"],
                estimated_monthly_savings_inr=(
                    float(a.get("savings_amount")) if (a.get("savings_amount")
                    and (a.get("savings_currency") or "").upper() == "INR") else None
                ),
                estimated_monthly_savings_usd=(
                    float(a.get("savings_amount")) if (a.get("savings_amount")
                    and (a.get("savings_currency") or "").upper() == "USD") else None
                ),
                priority=self._priority_from_impact(impact_label, cat),
                confidence=0.85,
                effort="Medium",
                timeline=self._timeline_from_priority(self._priority_from_impact(impact_label, cat)),
                evidence=[{
                    "kind":        "advisor",
                    "category":    a.get("category"),
                    "impact":      a.get("impact"),
                    "recommendation_type_id": a.get("recommendation_type_id"),
                }],
                scan_id=scan_id,
                tags=["advisor", cat] if cat else ["advisor"],
            )
            # Impact dimensions
            rec.cost_impact       = "high" if cat == "cost" and impact_label == "high" else ("medium" if cat == "cost" else "low")
            rec.security_impact   = "high" if cat == "security" and impact_label == "high" else ("medium" if cat == "security" else "low")
            rec.compliance_impact = "medium" if cat == "operationalexcellence" else "low"
            rec.technical_impact  = impact_label if impact_label in ("high", "medium", "low") else "medium"
            rec.business_impact   = impact_label if impact_label in ("high", "medium", "low") else "medium"
            out.append(rec)
        return out

    # ─────────── 3. From AI Analyst output ────────────────────────────────

    def from_ai_analysis(
        self,
        analysis: dict[str, Any],
        *,
        scan_id: str | None = None,
    ) -> list[EnterpriseRecommendation]:
        """
        Convert the `analysis.recommendations[]` array returned by the AI
        Analyst into structured records. The AI output already has priority,
        savings, etc. — we just enforce the schema.
        """
        a = (analysis or {}).get("analysis") or analysis or {}
        out: list[EnterpriseRecommendation] = []
        for r in a.get("recommendations", []) or []:
            prio = (r.get("priority") or "Medium").lower()
            priority_slug = {"high": "P1", "medium": "P2", "low": "P3"}.get(prio, "P2")
            rec = EnterpriseRecommendation(
                rec_id=self._stable_id("ai_analyst", r.get("title") or "", r.get("resource_name") or ""),
                source="ai_analyst",
                title=r.get("title") or "AI-generated recommendation",
                problem=r.get("detail") or r.get("title") or "",
                resource_name=r.get("resource_name"),
                category=(r.get("category") or "general").lower(),
                estimated_monthly_savings_inr=self._safe_float(r.get("estimated_monthly_savings_inr")),
                estimated_monthly_savings_usd=self._safe_float(r.get("estimated_monthly_savings_usd")),
                priority=priority_slug,
                effort=(r.get("effort") or "Medium").title(),
                timeline=(r.get("timeline") or "This Quarter").title(),
                confidence=0.7,
                evidence=[{"kind": "ai_analyst",
                           "model": (analysis or {}).get("model"),
                           "generated_at": (analysis or {}).get("generated_at")}],
                scan_id=scan_id,
                tags=["ai_analyst"],
            )
            cat = rec.category
            rec.cost_impact       = "high" if cat == "cost" else "medium"
            rec.business_impact   = priority_slug.replace("P0", "high").replace("P1", "high")\
                                                .replace("P2", "medium").replace("P3", "low")
            rec.technical_impact  = "medium"
            rec.security_impact   = "high" if cat == "security" else "low"
            rec.compliance_impact = "medium" if cat in ("security", "compliance") else "low"
            rec.implementation_steps = self._split_steps(rec.problem)
            rec.rollback_steps = [
                "Snapshot resource state before action",
                "Apply reverse operation via Azure portal or `az` CLI",
            ]
            out.append(rec)
        return out

    # ── Private factories per signal kind ────────────────────────────────────

    def _underutilised_compute(self, s: dict[str, Any], scan_id: str | None) -> EnterpriseRecommendation:
        savings = float(s.get("est_cost_inr") or 0) * 0.4   # heuristic: right-size saves ~40%
        return EnterpriseRecommendation(
            rec_id=self._stable_id("signal", "underutilised_compute",
                                   s.get("resource_name") or "",
                                   s.get("resource_type") or "",
                                   s.get("resource_group") or ""),
            source="signal",
            title=f"Right-size underutilised resource: {s.get('resource_name')}",
            problem=s.get("recommendation") or "CPU average is under 10% over 30 days.",
            resource_name=s.get("resource_name"),
            resource_type=s.get("resource_type"),
            category="cost_optimization",
            implementation_steps=[
                "Validate the resource is not used for batch / cron workloads",
                f"Stop the resource via `az vm deallocate -n {s.get('resource_name')}`",
                "Resize via Azure portal or `az vm resize --size <smaller>`",
                "Restart and verify application health",
            ],
            rollback_steps=[
                f"Resize back to original SKU: `{s.get('sku')}`",
                "Restart the resource",
            ],
            estimated_monthly_savings_inr=round(savings, 2) if savings > 0 else None,
            priority="P1" if savings > 5000 else "P2",
            cost_impact="high", technical_impact="low",
            business_impact="medium", security_impact="low", compliance_impact="low",
            confidence=0.9, effort="Low",
            timeline="This Week" if savings > 5000 else "This Month",
            evidence=[{"kind": "metric", "cpu_avg_pct": s.get("cpu_avg_pct"),
                       "cpu_max_pct": s.get("cpu_max_pct"), "sku": s.get("sku")}],
            scan_id=scan_id,
            tags=["cost", "right-size", "signal:underutilised_compute"],
        )

    def _idle_web_app(self, s: dict[str, Any], scan_id: str | None) -> EnterpriseRecommendation:
        savings = float(s.get("est_cost_inr") or 0) * 0.9
        return EnterpriseRecommendation(
            rec_id=self._stable_id("signal", "idle_web_apps",
                                   s.get("resource_name") or "",
                                   s.get("resource_group") or ""),
            source="signal",
            title=f"Delete or stop idle App Service: {s.get('resource_name')}",
            problem="Zero requests recorded in 30 days.",
            resource_name=s.get("resource_name"),
            category="cost_optimization",
            implementation_steps=[
                "Confirm with the application owner that no scheduled job exists",
                "Stop the App Service first to validate impact",
                "After a 7-day soak, delete the resource",
            ],
            rollback_steps=[
                "Restore from Azure recycle bin (within retention window) or redeploy",
            ],
            estimated_monthly_savings_inr=round(savings, 2) if savings > 0 else None,
            priority="P1" if savings > 1000 else "P2",
            cost_impact="high", technical_impact="medium",
            business_impact="medium", security_impact="low", compliance_impact="low",
            confidence=0.85, effort="Low", timeline="This Month",
            evidence=[{"kind": "metric", "requests_30d": 0, "sku": s.get("sku")}],
            scan_id=scan_id,
            tags=["cost", "delete", "signal:idle_web_apps"],
        )

    def _zero_tx_storage(self, s: dict[str, Any], scan_id: str | None) -> EnterpriseRecommendation:
        return EnterpriseRecommendation(
            rec_id=self._stable_id("signal", "zero_tx_storage",
                                   s.get("resource_name") or "",
                                   s.get("resource_group") or ""),
            source="signal",
            title=f"Review zero-transaction storage account: {s.get('resource_name')}",
            problem="Zero transactions in 30 days. Account may be orphaned.",
            resource_name=s.get("resource_name"),
            category="cost_optimization",
            implementation_steps=[
                "Inventory blob containers and file shares",
                "If empty or replaced: move to Archive tier or delete",
            ],
            rollback_steps=["Restore from soft-delete (within retention window)"],
            estimated_monthly_savings_inr=float(s.get("est_cost_inr") or 0),
            priority="P2",
            cost_impact="medium", security_impact="low",
            compliance_impact="medium",   # data-classification awareness
            business_impact="low", technical_impact="low",
            confidence=0.75, effort="Low", timeline="This Quarter",
            evidence=[{"kind": "metric", "transactions_30d": 0}],
            scan_id=scan_id,
            tags=["cost", "storage", "signal:zero_transaction_storage"],
        )

    def _high_memory(self, s: dict[str, Any], scan_id: str | None) -> EnterpriseRecommendation:
        return EnterpriseRecommendation(
            rec_id=self._stable_id("signal", "high_memory",
                                   s.get("resource_name") or "",
                                   s.get("resource_group") or ""),
            source="signal",
            title=f"Scale up memory-pressured plan: {s.get('resource_name')}",
            problem=f"Average memory {s.get('mem_avg')}% over 30 days; OOM risk.",
            resource_name=s.get("resource_name"),
            category="performance",
            implementation_steps=[
                "Schedule maintenance window",
                "Scale up SKU one tier (e.g. P1v3 → P2v3)",
                "Verify dependent apps recover",
            ],
            rollback_steps=["Scale back to original SKU"],
            priority="P1",
            cost_impact="medium", technical_impact="high",
            business_impact="high", security_impact="low", compliance_impact="low",
            confidence=0.9, effort="Medium", timeline="This Week",
            evidence=[{"kind": "metric", "mem_avg": s.get("mem_avg"),
                       "mem_p95": s.get("mem_p95")}],
            scan_id=scan_id,
            tags=["performance", "scale-up", "signal:high_memory_pressure"],
        )

    def _degraded(self, s: dict[str, Any], scan_id: str | None) -> EnterpriseRecommendation:
        return EnterpriseRecommendation(
            rec_id=self._stable_id("signal", "degraded",
                                   s.get("resource_name") or "",
                                   s.get("resource_type") or "",
                                   s.get("resource_group") or ""),
            source="signal",
            title=f"Investigate degraded resource: {s.get('resource_name')}",
            problem=f"Provisioning state: {s.get('provisioning_state')}.",
            resource_name=s.get("resource_name"),
            resource_type=s.get("resource_type"),
            category="governance",
            implementation_steps=[
                "Open the resource in Azure portal to inspect deployment history",
                "If unrecoverable, delete to stop charges",
            ],
            rollback_steps=["Redeploy from IaC if needed"],
            priority="P2",
            cost_impact="low", technical_impact="medium",
            business_impact="medium", security_impact="low", compliance_impact="medium",
            confidence=0.7, effort="Medium", timeline="This Month",
            evidence=[{"kind": "state", "provisioning_state": s.get("provisioning_state")}],
            scan_id=scan_id,
            tags=["governance", "signal:degraded_state"],
        )

    # ── helpers ──────────────────────────────────────────────────────────────

    @staticmethod
    def _stable_id(*parts: str) -> str:
        joined = "::".join(p.strip().lower() for p in parts if p)
        return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:20]

    @staticmethod
    def _split_steps(text: str) -> list[str]:
        if not text:
            return []
        # Try numbered/bulleted list first
        import re
        items = re.split(r"\n\s*(?:\d+\.|-|\*)\s+", text)
        items = [i.strip() for i in items if i.strip()]
        if len(items) <= 1:
            # Fall back to sentence split
            items = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
        return items[:8]   # cap

    @staticmethod
    def _priority_from_impact(impact: str, category: str) -> str:
        impact = (impact or "").lower()
        if impact == "high":
            return "P1" if category != "cost" else "P0"
        if impact == "medium":
            return "P2"
        return "P3"

    @staticmethod
    def _timeline_from_priority(priority: str) -> str:
        return {"P0": "This Week", "P1": "This Week", "P2": "This Month"}.get(priority, "This Quarter")

    @staticmethod
    def _safe_float(v: Any) -> float | None:
        try:
            if v is None:
                return None
            return float(v)
        except (TypeError, ValueError):
            return None
