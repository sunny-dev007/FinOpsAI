"""
Planner Agent data models (Phase 5).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal, Optional

TaskStatus = Literal["pending", "running", "complete", "failed", "skipped"]


# User-facing request domains (maps to knowledge category slugs)
REQUEST_DOMAINS = frozenset({
    "finops",
    "security",
    "compliance",
    "devops",
    "architecture",
    "business",
    "executive",
    "performance",
    "governance",
})

DOMAIN_TO_CATEGORY: dict[str, str] = {
    "finops":       "cost_optimization",
    "security":     "security",
    "compliance":   "compliance",
    "devops":       "devops",
    "architecture": "architecture",
    "business":     "business",
    "executive":    "executive_summary",
    "performance":  "performance",
    "governance":   "governance",
}


@dataclass
class RequestClassification:
    """Planner-level classification of the user request."""
    domain: str
    category_slug: str
    title: str
    confidence: float
    secondary_domains: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    resource_hints: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class CapabilityRequirement:
    """One internal capability the planner may invoke."""
    name: str
    enabled: bool
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PlanTask:
    """Single node in the execution plan / task graph."""
    id: str
    name: str
    capability: str
    depends_on: list[str] = field(default_factory=list)
    status: TaskStatus = "pending"
    parallel_group: Optional[str] = None
    params: dict[str, Any] = field(default_factory=dict)
    result_summary: dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    elapsed_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ExecutionPlan:
    """Ordered task graph for one planner run."""
    plan_id: str
    query: str
    classification: RequestClassification
    capabilities: list[CapabilityRequirement] = field(default_factory=list)
    tasks: list[PlanTask] = field(default_factory=list)
    sub_queries: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "query": self.query,
            "classification": self.classification.to_dict(),
            "capabilities": [c.to_dict() for c in self.capabilities],
            "tasks": [t.to_dict() for t in self.tasks],
            "sub_queries": self.sub_queries,
        }


@dataclass
class PlannerMetricsSnapshot:
    elapsed_seconds: float = 0.0
    tasks_total: int = 0
    tasks_succeeded: int = 0
    tasks_failed: int = 0
    retrieval_tasks: int = 0
    hits_before_merge: int = 0
    hits_after_dedupe: int = 0
    hits_final: int = 0
    sub_queries_executed: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PlannerRequest:
    query: str
    scan_id: Optional[str] = None
    subscription_ids: list[str] = field(default_factory=list)
    resource_types: list[str] = field(default_factory=list)
    billing_months: list[str] = field(default_factory=list)
    priority: Optional[str] = None
    domain: Optional[str] = None
    top_k: int = 20
    rerank: bool = True
    compress: bool = True
    max_context_tokens: int = 6000
    generate_answer: bool = False
    llm_provider: Optional[str] = None
    debug: bool = False
    plan_only: bool = False
    include_recommendations: bool = False
    chat_mode: bool = False

    @classmethod
    def from_body(cls, body: dict[str, Any] | None) -> PlannerRequest:
        body = body or {}
        query = (body.get("query") or body.get("message") or "").strip()
        if not query:
            raise ValueError("query (or message) is required")
        return cls(
            query=query,
            scan_id=body.get("scan_id"),
            subscription_ids=list(body.get("subscription_ids") or []),
            resource_types=[t.lower() for t in (body.get("resource_types") or [])],
            billing_months=list(body.get("billing_months") or []),
            priority=body.get("priority"),
            domain=(body.get("domain") or body.get("category") or "").strip().lower() or None,
            top_k=int(body.get("top_k") or 20),
            rerank=bool(body.get("rerank", True)),
            compress=bool(body.get("compress", True)),
            max_context_tokens=int(body.get("max_context_tokens") or 6000),
            generate_answer=bool(body.get("generate_answer", False)),
            llm_provider=body.get("llm_provider"),
            debug=bool(body.get("debug", False)),
            plan_only=bool(body.get("plan_only", False)),
            include_recommendations=bool(body.get("include_recommendations", False)),
            chat_mode=bool(body.get("chat_mode", False)),
        )


@dataclass
class PlannerResult:
    query: str
    classification: RequestClassification
    plan: ExecutionPlan
    hits: list[Any] = field(default_factory=list)
    citations: list[Any] = field(default_factory=list)
    compressed_context: str = ""
    evidence: Optional[Any] = None
    confidence: Optional[Any] = None
    prompt: str = ""
    answer: Optional[str] = None
    metrics: Optional[PlannerMetricsSnapshot] = None
    diagnostics: dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    warnings: list[str] = field(default_factory=list)
    recommendations: list[Any] = field(default_factory=list)
    executive_summary: Optional[Any] = None

    def to_dict(self) -> dict[str, Any]:
        def _ser(obj):
            return obj.to_dict() if hasattr(obj, "to_dict") else obj

        return {
            "query": self.query,
            "classification": self.classification.to_dict(),
            "plan": self.plan.to_dict(),
            "hits": [_ser(h) for h in self.hits],
            "citations": [_ser(c) for c in self.citations],
            "compressed_context": self.compressed_context,
            "evidence": _ser(self.evidence) if self.evidence else None,
            "confidence": _ser(self.confidence) if self.confidence else None,
            "prompt": self.prompt,
            "answer": self.answer,
            "metrics": _ser(self.metrics) if self.metrics else None,
            "diagnostics": self.diagnostics,
            "error": self.error,
            "warnings": self.warnings,
            "recommendations": [_ser(r) for r in self.recommendations],
            "executive_summary": _ser(self.executive_summary) if self.executive_summary else None,
        }
