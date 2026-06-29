"""
Hybrid retrieval orchestrator — full enterprise pipeline.

User Question → Intent → Filters → [Vector + Keyword + SQL + Graph]
→ RRF → Cross-Encoder Rerank → Compress → Evidence → Confidence
→ Citations → Prompt → (optional) LLM Answer
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, Optional

from agentic.retrieval.citations import build_citations
from agentic.retrieval.compressor import compress_hits, count_tokens
from agentic.retrieval.confidence import score_confidence
from agentic.retrieval.evidence import validate_evidence
from agentic.retrieval.filters import build_filters
from agentic.retrieval.graph_search import graph_search
from agentic.retrieval.intent import detect_intent
from agentic.retrieval.keyword_search import keyword_search
from agentic.retrieval.llm_answer import generate_answer
from agentic.retrieval.metrics import RetrievalTimer, record_run
from agentic.retrieval.models import (
    RetrievalMetricsSnapshot,
    RetrievalRequest,
    RetrievalResult,
)
from agentic.retrieval.prompt_builder import build_prompt
from agentic.retrieval.reranker import rerank_hits
from agentic.retrieval.rrf import reciprocal_rank_fusion
from agentic.retrieval.sql_search import sql_search
from agentic.retrieval.vector_search import vector_search
from config.settings import get_settings
from utils.logger import get_logger

log = get_logger(__name__)

_LAST_STATUS: dict[str, Any] = {"status": "never_run"}


async def run_retrieval(request: RetrievalRequest) -> RetrievalResult:
    """Execute the full hybrid retrieval pipeline."""
    started_iso = _now_iso()
    metrics = RetrievalMetricsSnapshot()
    intent = detect_intent(request.query)
    filters = build_filters(request, intent)

    # Apply request-level filter overrides onto filters object
    if request.scan_id:
        filters.scan_id = request.scan_id

    result = RetrievalResult(
        query=request.query,
        intent=intent,
        filters=filters,
    )

    s = get_settings()
    ranked_lists: dict[str, list] = {}

    with RetrievalTimer(metrics):
        try:
            # ── Parallel search legs ───────────────────────────────────────
            tasks: dict[str, Any] = {
                "vector": vector_search(
                    request.query, filters, top_k=request.vector_top_k,
                ),
            }
            if request.include_keyword and s.retrieval_keyword_enabled:
                tasks["keyword"] = keyword_search(
                    request.query, filters, top_k=request.keyword_top_k,
                )
            if request.include_sql and s.retrieval_sql_enabled:
                tasks["sql"] = sql_search(
                    request.query, filters, top_k=request.sql_top_k,
                )
            if request.include_graph and s.retrieval_graph_enabled:
                tasks["graph"] = graph_search(
                    request.query,
                    intent.resource_hints,
                    filters,
                    hops=request.graph_hops,
                    top_k=request.top_k,
                )

            keys = list(tasks.keys())
            outcomes = await asyncio.gather(*tasks.values(), return_exceptions=True)

            for key, outcome in zip(keys, outcomes):
                if isinstance(outcome, Exception):
                    log.warning("retrieval.leg.failed", leg=key, error=str(outcome)[:200])
                    result.warnings.append(f"{key} leg failed: {outcome}")
                    metrics.legs_skipped.append(key)
                    ranked_lists[key] = []
                else:
                    ranked_lists[key] = outcome
                    metrics.legs_used.append(key)
                    setattr(metrics, f"{key}_hits", len(outcome))

            if not any(ranked_lists.values()):
                result.error = "All search legs returned zero results"
                result.evidence = validate_evidence(request.query, [])
                result.confidence = score_confidence(intent, [], result.evidence)
                return _finalize(result, metrics, started_iso)

            # ── RRF fusion ───────────────────────────────────────────────
            fused = reciprocal_rank_fusion(
                ranked_lists,
                k=s.retrieval_rrf_k,
                top_n=request.top_k,
            )
            metrics.fused_hits = len(fused)

            # ── Cross-encoder rerank ─────────────────────────────────────
            if request.rerank:
                fused = await rerank_hits(request.query, fused, top_n=request.top_k)
            metrics.reranked_hits = len(fused)
            result.hits = fused

            # ── Compress ───────────────────────────────────────────────
            if request.compress:
                result.compressed_context = compress_hits(
                    fused,
                    max_tokens=request.max_context_tokens,
                    query=request.query,
                )
                metrics.compressed_tokens = count_tokens(result.compressed_context)
            else:
                result.compressed_context = "\n\n".join(h.text for h in fused)

            # ── Evidence + confidence ────────────────────────────────────
            result.evidence = validate_evidence(request.query, fused)
            result.confidence = score_confidence(intent, fused, result.evidence)

            # ── Citations + prompt ───────────────────────────────────────
            result.citations = build_citations(fused)
            result.prompt = build_prompt(
                request.query,
                result.compressed_context,
                result.citations,
                intent,
                filters,
                result.confidence,
            )

            # ── Optional LLM answer ────────────────────────────────────
            if request.generate_answer and s.retrieval_generate_answer_enabled:
                result.answer = await generate_answer(
                    result.prompt,
                    provider=request.llm_provider,
                )

            if _should_attach_recommendations(request):
                await _attach_recommendations(result, request)

            log.info(
                "retrieval.pipeline.done",
                query_len=len(request.query),
                hits=len(fused),
                confidence=result.confidence.level,
                legs=metrics.legs_used,
                elapsed=metrics.elapsed_seconds,
            )

        except Exception as exc:
            log.exception("retrieval.pipeline.failed")
            result.error = f"{type(exc).__name__}: {exc}"
            record_run(metrics, error=True)
            return _finalize(result, metrics, started_iso)

    record_run(metrics, error=bool(result.error))
    return _finalize(result, metrics, started_iso)


def _finalize(
    result: RetrievalResult,
    metrics: RetrievalMetricsSnapshot,
    started_at: str,
) -> RetrievalResult:
    result.metrics = metrics
    _LAST_STATUS.clear()
    _LAST_STATUS.update({
        "status": "error" if result.error else "complete",
        "started_at": started_at,
        "finished_at": _now_iso(),
        "query": result.query,
        "hits": len(result.hits),
        "confidence": result.confidence.level if result.confidence else None,
        "metrics": metrics.to_dict(),
        "error": result.error,
        "warnings": result.warnings,
    })
    return result


def last_status() -> dict[str, Any]:
    return dict(_LAST_STATUS)


def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _should_attach_recommendations(request: RetrievalRequest) -> bool:
    s = get_settings()
    if not getattr(s, "recommendations_enabled", False):
        return False
    return bool(
        request.include_recommendations
        or getattr(s, "recommendations_auto_attach_retrieval", False)
    )


async def _attach_recommendations(result: RetrievalResult, request: RetrievalRequest) -> None:
    from agentic.recommendations.pipeline import enrich_hits_to_recommendations
    rec_result = await enrich_hits_to_recommendations(
        result.hits,
        query=request.query,
        scan_id=request.scan_id,
        domain_hint=request.enterprise_category,
    )
    result.recommendations = rec_result.recommendations
    result.executive_summary = rec_result.executive_summary
    if rec_result.warnings:
        result.warnings.extend(rec_result.warnings)
