"""
Planner Agent orchestrator — sits between user requests and the Retrieval Engine.

Flow:
  classify → plan → parallel retrieval legs → merge → RRF → rerank
  → validate → prompt context → optional LLM answer
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

from agentic.planner.classifier import classify_request
from agentic.planner.coordinator import execute_plan
from agentic.planner.execution_plan import build_execution_plan
from agentic.planner.merge import merge_hits
from agentic.planner.metrics import record_run
from agentic.planner.models import (
    PlannerMetricsSnapshot,
    PlannerRequest,
    PlannerResult,
)
from agentic.planner.task_graph import TaskGraph
from agentic.retrieval.citations import build_citations
from agentic.retrieval.compressor import compress_hits, count_tokens
from agentic.retrieval.confidence import score_confidence
from agentic.retrieval.evidence import validate_evidence
from agentic.retrieval.llm_answer import generate_answer
from agentic.retrieval.models import QueryIntent, RetrievalFilters, RetrievalHit
from agentic.retrieval.prompt_builder import build_prompt
from agentic.retrieval.reranker import rerank_hits
from agentic.retrieval.rrf import reciprocal_rank_fusion
from agentic.mcp.gateway import get_gateway
from config.settings import get_settings
from utils.logger import get_logger

log = get_logger(__name__)

_LAST_STATUS: dict[str, Any] = {"status": "never_run"}

# Shared mutable state during one run (handlers close over this)
_RUN_CTX: dict[str, Any] = {}


async def run_planner(request: PlannerRequest) -> PlannerResult:
    """Execute the full planner pipeline."""
    started = time.monotonic()
    started_iso = _now_iso()
    metrics = PlannerMetricsSnapshot()

    classification = classify_request(request.query, domain_override=request.domain)
    plan = build_execution_plan(request, classification)
    metrics.tasks_total = len(plan.tasks)

    result = PlannerResult(
        query=request.query,
        classification=classification,
        plan=plan,
    )

    if request.plan_only:
        result.diagnostics = {"mode": "plan_only", "plan": plan.to_dict()}
        return _finalize(result, metrics, started, started_iso)

    _RUN_CTX.clear()
    _RUN_CTX["request"] = request
    _RUN_CTX["classification"] = classification
    _RUN_CTX["all_hits"] = []
    _RUN_CTX["merged_hits"] = []
    _RUN_CTX["final_hits"] = []

    graph = TaskGraph(plan.tasks)
    handlers = _build_handlers(request, classification, metrics)

    try:
        await execute_plan(
            graph,
            handlers,
            max_parallel=get_settings().planner_max_parallel_tasks,
        )
    except Exception as exc:
        log.exception("planner.execute.failed")
        result.error = f"{type(exc).__name__}: {exc}"
        record_run(metrics, domain=classification.domain, error=True)
        return _finalize(result, metrics, started, started_iso)

    # Sync task statuses back to plan
    for task in plan.tasks:
        updated = graph.tasks.get(task.id)
        if updated:
            task.status = updated.status
            task.error = updated.error
            task.elapsed_ms = updated.elapsed_ms
            task.result_summary = updated.result_summary

    metrics.tasks_succeeded = sum(1 for t in plan.tasks if t.status == "complete")
    metrics.tasks_failed = sum(1 for t in plan.tasks if t.status == "failed")

    final_hits: list[RetrievalHit] = _RUN_CTX.get("final_hits") or []
    result.hits = final_hits
    result.compressed_context = _RUN_CTX.get("compressed_context", "")
    result.citations = _RUN_CTX.get("citations") or []
    result.evidence = _RUN_CTX.get("evidence")
    result.confidence = _RUN_CTX.get("confidence")
    result.prompt = _RUN_CTX.get("prompt", "")
    result.answer = _RUN_CTX.get("answer")
    result.warnings = _RUN_CTX.get("warnings") or []

    if not final_hits and not result.error:
        result.warnings.append("Planner completed but returned zero hits")

    if request.debug:
        result.diagnostics = {
            "tasks": [t.to_dict() for t in plan.tasks],
            "hits_before_merge": metrics.hits_before_merge,
            "hits_after_dedupe": metrics.hits_after_dedupe,
            "sub_queries": plan.sub_queries,
        }

    if _should_attach_recommendations(request):
        await _attach_recommendations(result, request, classification)

    record_run(metrics, domain=classification.domain, error=bool(result.error))
    log.info(
        "planner.pipeline.done",
        domain=classification.domain,
        hits=len(final_hits),
        tasks_ok=metrics.tasks_succeeded,
        elapsed=round(time.monotonic() - started, 2),
    )
    return _finalize(result, metrics, started, started_iso)


def build_plan_only(request: PlannerRequest) -> PlannerResult:
    """Synchronous plan generation for diagnostics (no retrieval execution)."""
    classification = classify_request(request.query, domain_override=request.domain)
    plan = build_execution_plan(request, classification)
    return PlannerResult(
        query=request.query,
        classification=classification,
        plan=plan,
        diagnostics={"mode": "plan_only"},
    )


def _build_handlers(request, classification, metrics):
    s = get_settings()

    async def retrieve_leg(task):
        leg = task.params.get("leg")
        sub_q = task.params.get("sub_query", request.query)
        cat_slug = task.params.get("category_slug", classification.category_slug)

        tool_name = f"retrieval.{leg}"
        gw_args: dict[str, Any] = {
            "query": sub_q,
            "enterprise_category": cat_slug,
            "top_k": request.top_k,
            "resource_hints": list(classification.resource_hints),
        }
        if request.scan_id:
            gw_args["scan_id"] = request.scan_id
        if request.subscription_ids:
            gw_args["subscription_ids"] = list(request.subscription_ids)
        if request.resource_types:
            gw_args["resource_types"] = list(request.resource_types)
        if request.billing_months:
            gw_args["billing_months"] = list(request.billing_months)
        if request.priority:
            gw_args["priority"] = request.priority

        result = await get_gateway().invoke(tool_name, gw_args)
        if not result.success:
            raise RuntimeError(result.error or f"Gateway invoke failed for {tool_name}")
        raw_hits = result.output or []
        hits: list[RetrievalHit] = []
        if isinstance(raw_hits, list):
            hits = [RetrievalHit.from_dict(h) if isinstance(h, dict) else h for h in raw_hits]
        for h in hits:
            h.metadata["sub_query"] = sub_q
            h.metadata["planner_domain"] = classification.domain
        _RUN_CTX.setdefault("all_hits", []).extend(hits)
        metrics.retrieval_tasks += 1
        task.result_summary = {"leg": leg, "hits": len(hits), "sub_query": sub_q[:60]}

    async def merge_task(task):
        raw = _RUN_CTX.get("all_hits") or []
        metrics.hits_before_merge = len(raw)
        merged = merge_hits([raw])
        metrics.hits_after_dedupe = len(merged)

        # Group by source for RRF
        by_source: dict[str, list[RetrievalHit]] = {}
        for h in merged:
            by_source.setdefault(h.source, []).append(h)
        for src in by_source:
            by_source[src].sort(key=lambda x: x.score, reverse=True)

        fused = reciprocal_rank_fusion(by_source, k=s.retrieval_rrf_k, top_n=request.top_k)
        _RUN_CTX["merged_hits"] = fused
        task.result_summary = {"fused": len(fused)}

    async def rerank_task(task):
        fused = _RUN_CTX.get("merged_hits") or []
        if request.rerank and s.retrieval_rerank_enabled:
            fused = await rerank_hits(request.query, fused, top_n=request.top_k)
        _RUN_CTX["final_hits"] = fused
        metrics.hits_final = len(fused)
        task.result_summary = {"final_hits": len(fused)}

    async def validate_task(task):
        hits = _RUN_CTX.get("final_hits") or []
        intent = QueryIntent(
            primary_category=classification.category_slug,
            secondary_categories=[],
            confidence=classification.confidence,
            keywords=classification.keywords,
            resource_hints=classification.resource_hints,
        )
        evidence = validate_evidence(request.query, hits)
        confidence = score_confidence(intent, hits, evidence)
        _RUN_CTX["evidence"] = evidence
        _RUN_CTX["confidence"] = confidence
        task.result_summary = {
            "evidence_valid": evidence.valid,
            "confidence": confidence.level,
        }

    async def build_context_task(task):
        hits = _RUN_CTX.get("final_hits") or []
        confidence = _RUN_CTX.get("confidence")
        evidence = _RUN_CTX.get("evidence")
        if request.compress:
            ctx = compress_hits(hits, max_tokens=request.max_context_tokens, query=request.query)
        else:
            ctx = "\n\n".join(h.text for h in hits)
        citations = build_citations(hits)
        filters = RetrievalFilters(
            scan_id=request.scan_id,
            subscription_ids=request.subscription_ids,
            enterprise_category=classification.category_slug,
        )
        intent = QueryIntent(
            primary_category=classification.category_slug,
            confidence=classification.confidence,
            keywords=classification.keywords,
        )
        prompt = build_prompt(
            request.query, ctx, citations, intent, filters, confidence,
        )
        _RUN_CTX["compressed_context"] = ctx
        _RUN_CTX["citations"] = citations
        _RUN_CTX["prompt"] = prompt
        task.result_summary = {
            "context_tokens": count_tokens(ctx),
            "citations": len(citations),
        }

    async def answer_task(task):
        if request.generate_answer and s.retrieval_generate_answer_enabled:
            ans = await generate_answer(
                _RUN_CTX.get("prompt", ""),
                provider=request.llm_provider,
            )
            _RUN_CTX["answer"] = ans
            task.result_summary = {"answer_len": len(ans or "")}

    return {
        "retrieve_vector": retrieve_leg,
        "retrieve_keyword": retrieve_leg,
        "retrieve_sql": retrieve_leg,
        "retrieve_graph": retrieve_leg,
        "merge": merge_task,
        "rerank": rerank_task,
        "validate": validate_task,
        "build_context": build_context_task,
        "llm_answer": answer_task,
    }


def _finalize(result, metrics, started, started_iso):
    metrics.elapsed_seconds = round(time.monotonic() - started, 3)
    result.metrics = metrics
    _LAST_STATUS.clear()
    _LAST_STATUS.update({
        "status": "error" if result.error else "complete",
        "started_at": started_iso,
        "finished_at": _now_iso(),
        "query": result.query,
        "domain": result.classification.domain,
        "hits": len(result.hits),
        "metrics": metrics.to_dict(),
        "error": result.error,
    })
    return result


def last_status() -> dict[str, Any]:
    return dict(_LAST_STATUS)


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _should_attach_recommendations(request) -> bool:
    s = get_settings()
    if not getattr(s, "recommendations_enabled", False):
        return False
    return bool(
        request.include_recommendations
        or getattr(s, "recommendations_auto_attach_planner", False)
    )


async def _attach_recommendations(result, request, classification) -> None:
    from agentic.recommendations.pipeline import enrich_hits_to_recommendations
    rec_result = await enrich_hits_to_recommendations(
        result.hits,
        query=request.query,
        scan_id=request.scan_id,
        domain_hint=classification.domain,
    )
    result.recommendations = rec_result.recommendations
    result.executive_summary = rec_result.executive_summary
    if rec_result.warnings:
        result.warnings.extend(rec_result.warnings)
