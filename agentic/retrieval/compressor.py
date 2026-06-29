"""
Context compression — fit evidence into a token budget using tiktoken.

Strategy: keep highest-scored hits first; truncate individual chunks;
insert section headers for traceability.
"""

from __future__ import annotations

from agentic.retrieval.models import RetrievalHit
from utils.logger import get_logger

log = get_logger(__name__)

_ENCODER = None
_USE_CHAR_FALLBACK = False


def _encoder():
    global _ENCODER, _USE_CHAR_FALLBACK
    if _ENCODER is None and not _USE_CHAR_FALLBACK:
        try:
            import tiktoken  # type: ignore
            try:
                _ENCODER = tiktoken.get_encoding("cl100k_base")
            except Exception:
                _ENCODER = tiktoken.encoding_for_model("gpt-4o-mini")
        except Exception:
            _USE_CHAR_FALLBACK = True
            log.debug("retrieval.compressor.tiktoken_unavailable_using_char_fallback")
    return _ENCODER


def count_tokens(text: str) -> int:
    enc = _encoder()
    if enc is None:
        return max(1, len(text or "") // 4)
    return len(enc.encode(text or ""))


def compress_hits(
    hits: list[RetrievalHit],
    *,
    max_tokens: int = 6000,
    query: str = "",
) -> str:
    """
    Build a compressed context string from ranked hits within token budget.
    """
    if not hits:
        return ""

    enc = _encoder()
    parts: list[str] = []
    used = count_tokens(f"Query: {query}\n\nEvidence:\n") if query else 0

    for i, hit in enumerate(hits, start=1):
        header = f"[{i}] ({hit.source}) {hit.title or hit.hit_id}\n"
        body = hit.text.strip()
        chunk = header + body + "\n\n"
        tokens = count_tokens(chunk)

        if used + tokens > max_tokens:
            remaining = max_tokens - used - count_tokens(header) - 10
            if remaining <= 50:
                break
            if enc is not None:
                body_tokens = enc.encode(body)[:remaining]
                body = enc.decode(body_tokens) + "…"
            else:
                body = body[: remaining * 4] + "…"
            chunk = header + body + "\n\n"
            parts.append(chunk)
            used = max_tokens
            break

        parts.append(chunk)
        used += tokens

    result = "".join(parts).strip()
    log.info(
        "retrieval.compressor.done",
        hits_in=len(hits),
        tokens=count_tokens(result),
        max_tokens=max_tokens,
    )
    return result
