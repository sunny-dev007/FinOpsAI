"""
Cross-encoder reranker using fastembed (local CPU, no API cost).

Lazy-loads TextCrossEncoder on first use. Falls back to RRF order when
reranking is disabled or fastembed is unavailable.
"""

from __future__ import annotations

import asyncio

from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from agentic.retrieval.models import RetrievalHit
from config.settings import get_settings
from utils.logger import get_logger

log = get_logger(__name__)

_CROSS_ENCODER = None


def _get_cross_encoder():
    global _CROSS_ENCODER
    if _CROSS_ENCODER is None:
        from fastembed.rerank.cross_encoder import TextCrossEncoder  # type: ignore

        model = get_settings().retrieval_rerank_model
        log.info("retrieval.reranker.loading", model=model)
        _CROSS_ENCODER = TextCrossEncoder(model_name=model)
    return _CROSS_ENCODER


async def rerank_hits(
    query: str,
    hits: list[RetrievalHit],
    *,
    top_n: int | None = None,
) -> list[RetrievalHit]:
    """Re-score hits with a cross-encoder and return top-N."""
    if not hits:
        return []

    s = get_settings()
    top_n = top_n or s.retrieval_rerank_top_n

    if not s.retrieval_rerank_enabled:
        return hits[:top_n]

    documents = [h.text[:2000] for h in hits]
    try:
        scores = await _rerank_with_retry(query, documents)
    except Exception as exc:
        log.warning("retrieval.reranker.failed", error=str(exc)[:200])
        return hits[:top_n]

    for hit, score in zip(hits, scores):
        hit.rerank_score = float(score)

    ranked = sorted(hits, key=lambda h: h.rerank_score or 0.0, reverse=True)
    log.info("retrieval.reranker.done", in_count=len(hits), out_count=min(top_n, len(ranked)))
    return ranked[:top_n]


async def _rerank_with_retry(query: str, documents: list[str]) -> list[float]:
    loop = asyncio.get_running_loop()
    encoder = _get_cross_encoder()

    async for attempt in AsyncRetrying(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=8),
        retry=retry_if_exception_type(Exception),
        reraise=True,
    ):
        with attempt:
            scores = await loop.run_in_executor(
                None,
                lambda: list(encoder.rerank(query, documents)),
            )
            return scores
    return [0.0] * len(documents)
