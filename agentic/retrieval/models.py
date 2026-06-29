"""
Data models for the Enterprise Hybrid Retrieval Engine.

All structures are plain dataclasses / dicts — no ORM, no side effects.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal, Optional

SourceLeg = Literal["vector", "keyword", "sql", "graph"]


@dataclass
class RetrievalFilters:
    """Normalized metadata filters applied across all search legs."""
    scan_id: Optional[str] = None
    subscription_ids: list[str] = field(default_factory=list)
    resource_types: list[str] = field(default_factory=list)
    billing_months: list[str] = field(default_factory=list)
    signal_category: Optional[str] = None
    enterprise_category: Optional[str] = None
    priority: Optional[str] = None
    tenant_id: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class QueryIntent:
    """Detected intent from the user question."""
    primary_category: str
    secondary_categories: list[str] = field(default_factory=list)
    confidence: float = 0.0
    keywords: list[str] = field(default_factory=list)
    resource_hints: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RetrievalHit:
    """One evidence item from any search leg."""
    hit_id: str
    source: SourceLeg
    text: str
    score: float = 0.0
    rrf_score: float = 0.0
    rerank_score: Optional[float] = None
    title: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    ranks: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RetrievalHit:
        return cls(
            hit_id=data["hit_id"],
            source=data["source"],
            text=data.get("text", ""),
            score=float(data.get("score", 0.0)),
            rrf_score=float(data.get("rrf_score", 0.0)),
            rerank_score=data.get("rerank_score"),
            title=data.get("title", ""),
            metadata=dict(data.get("metadata") or {}),
            ranks=dict(data.get("ranks") or {}),
        )


@dataclass
class Citation:
    """Structured citation for downstream LLM / UI."""
    cite_id: str
    source: SourceLeg
    label: str
    excerpt: str
    scan_id: Optional[str] = None
    resource_id: Optional[str] = None
    url_hint: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class EvidenceReport:
    """Result of evidence validation."""
    valid: bool
    total_hits: int
    validated_hits: int
    gaps: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ConfidenceReport:
    """Aggregate confidence for the retrieval bundle."""
    level: Literal["high", "medium", "low"]
    score: float
    factors: dict[str, float] = field(default_factory=dict)
    rationale: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RetrievalMetricsSnapshot:
    """Per-run timing and leg counts."""
    elapsed_seconds: float = 0.0
    vector_hits: int = 0
    keyword_hits: int = 0
    sql_hits: int = 0
    graph_hits: int = 0
    fused_hits: int = 0
    reranked_hits: int = 0
    compressed_tokens: int = 0
    legs_used: list[str] = field(default_factory=list)
    legs_skipped: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RetrievalRequest:
    """Validated retrieval input."""
    query: str
    scan_id: Optional[str] = None
    subscription_ids: list[str] = field(default_factory=list)
    resource_types: list[str] = field(default_factory=list)
    billing_months: list[str] = field(default_factory=list)
    enterprise_category: Optional[str] = None
    signal_category: Optional[str] = None
    priority: Optional[str] = None
    top_k: int = 20
    vector_top_k: int = 15
    keyword_top_k: int = 8
    sql_top_k: int = 10
    graph_hops: int = 1
    include_keyword: bool = True
    include_sql: bool = True
    include_graph: bool = True
    rerank: bool = True
    compress: bool = True
    max_context_tokens: int = 6000
    generate_answer: bool = False
    llm_provider: Optional[str] = None
    include_recommendations: bool = False

    @classmethod
    def from_body(cls, body: dict[str, Any] | None) -> RetrievalRequest:
        body = body or {}
        query = (body.get("query") or "").strip()
        if not query:
            raise ValueError("query is required")
        return cls(
            query=query,
            scan_id=body.get("scan_id"),
            subscription_ids=list(body.get("subscription_ids") or []),
            resource_types=[t.lower() for t in (body.get("resource_types") or [])],
            billing_months=list(body.get("billing_months") or []),
            enterprise_category=body.get("enterprise_category"),
            signal_category=body.get("signal_category"),
            priority=body.get("priority"),
            top_k=int(body.get("top_k") or 20),
            vector_top_k=int(body.get("vector_top_k") or 15),
            keyword_top_k=int(body.get("keyword_top_k") or 8),
            sql_top_k=int(body.get("sql_top_k") or 10),
            graph_hops=int(body.get("graph_hops") or 1),
            include_keyword=bool(body.get("include_keyword", True)),
            include_sql=bool(body.get("include_sql", True)),
            include_graph=bool(body.get("include_graph", True)),
            rerank=bool(body.get("rerank", True)),
            compress=bool(body.get("compress", True)),
            max_context_tokens=int(body.get("max_context_tokens") or 6000),
            generate_answer=bool(body.get("generate_answer", False)),
            llm_provider=body.get("llm_provider"),
            include_recommendations=bool(body.get("include_recommendations", False)),
        )


@dataclass
class RetrievalResult:
    """Full pipeline output."""
    query: str
    intent: QueryIntent
    filters: RetrievalFilters
    hits: list[RetrievalHit] = field(default_factory=list)
    citations: list[Citation] = field(default_factory=list)
    compressed_context: str = ""
    evidence: EvidenceReport | None = None
    confidence: ConfidenceReport | None = None
    prompt: str = ""
    answer: Optional[str] = None
    metrics: RetrievalMetricsSnapshot | None = None
    error: Optional[str] = None
    warnings: list[str] = field(default_factory=list)
    recommendations: list[Any] = field(default_factory=list)
    executive_summary: Optional[Any] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "query": self.query,
            "intent": self.intent.to_dict(),
            "filters": self.filters.to_dict(),
            "hits": [h.to_dict() for h in self.hits],
            "citations": [c.to_dict() for c in self.citations],
            "compressed_context": self.compressed_context,
            "evidence": self.evidence.to_dict() if self.evidence else None,
            "confidence": self.confidence.to_dict() if self.confidence else None,
            "prompt": self.prompt,
            "answer": self.answer,
            "metrics": self.metrics.to_dict() if self.metrics else None,
            "error": self.error,
            "warnings": self.warnings,
            "recommendations": [
                r.to_dict() if hasattr(r, "to_dict") else r for r in self.recommendations
            ],
            "executive_summary": (
                self.executive_summary.to_dict()
                if self.executive_summary and hasattr(self.executive_summary, "to_dict")
                else self.executive_summary
            ),
        }
