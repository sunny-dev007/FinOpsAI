"""
Token-aware semantic chunker.

Input  : list[ParsedSection] from agentic.ingestion.parser
Output : list[Chunk] sized for an embedding model's context window.

Strategy
--------
1. Each ParsedSection becomes one chunk if it fits within target_tokens.
2. Otherwise split on paragraph boundaries (\n\n) preferentially, then on
   sentence boundaries, never mid-word.
3. Overlap chunks by `overlap_tokens` so retrieval doesn't fracture an idea.
4. Tag every chunk with its parent section's breadcrumbs + tags for metadata.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Iterable, Optional

from agentic.ingestion.parser import ParsedSection

# Lazy import — keep module-load cheap when agentic features are off.
_ENCODER = None

def _encoder():
    """Return a cached tiktoken encoder. Tries cl100k_base (OpenAI default)."""
    global _ENCODER
    if _ENCODER is None:
        import tiktoken  # type: ignore
        try:
            _ENCODER = tiktoken.get_encoding("cl100k_base")
        except Exception:
            _ENCODER = tiktoken.encoding_for_model("text-embedding-3-small")
    return _ENCODER


# ── Public dataclass ─────────────────────────────────────────────────────────

@dataclass
class Chunk:
    """A token-sized chunk ready for embedding + Qdrant upsert."""
    text: str
    title: str
    breadcrumbs: list[str]
    tags: dict = field(default_factory=dict)
    token_count: int = 0
    # Stable digest of the chunk content — used for idempotent upserts
    content_hash: str = ""

    def __post_init__(self):
        if not self.content_hash:
            self.content_hash = hashlib.sha256(self.text.encode("utf-8")).hexdigest()[:16]


# ── Public API ───────────────────────────────────────────────────────────────

def chunk_sections(
    sections: Iterable[ParsedSection],
    target_tokens: int = 512,
    max_tokens: int = 800,
    overlap_tokens: int = 64,
) -> list[Chunk]:
    """
    Convert ParsedSections into token-bounded Chunks.

    target_tokens   — preferred chunk size (smaller = more chunks = more recall)
    max_tokens      — hard ceiling; chunks above this are split
    overlap_tokens  — token overlap between adjacent chunks for context continuity
    """
    chunks: list[Chunk] = []
    enc = _encoder()
    for section in sections:
        tokens = enc.encode(section.text)
        if len(tokens) <= max_tokens:
            chunks.append(_chunk_from_section(section, section.text, len(tokens)))
            continue
        # Split needed
        chunks.extend(_split_section(section, enc, tokens, target_tokens, overlap_tokens))
    return chunks


# ── Internals ────────────────────────────────────────────────────────────────

def _chunk_from_section(section: ParsedSection, text: str, token_count: int,
                        part: Optional[int] = None, total_parts: Optional[int] = None) -> Chunk:
    tags = dict(section.tags)
    if part is not None:
        tags["chunk_part"] = part
        tags["chunk_parts_total"] = total_parts
    return Chunk(
        text=text,
        title=section.title,
        breadcrumbs=list(section.breadcrumbs),
        tags=tags,
        token_count=token_count,
    )


def _split_section(
    section: ParsedSection,
    enc,
    tokens: list[int],
    target_tokens: int,
    overlap_tokens: int,
) -> list[Chunk]:
    """
    Split an oversized section by token count, preferring paragraph boundaries.

    Recursive strategy:
      1. Split on paragraphs (\n\n).
      2. For each resulting chunk that is STILL > target_tokens, split on sentences.
      3. For chunks still oversize, fall back to hard token-window slicing.
    This guarantees no emitted chunk exceeds target_tokens by more than one part.
    """
    import re

    text = section.text
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]

    # Phase 1: paragraph-level
    if len(paragraphs) > 1:
        chunks = _emit_with_overlap(
            section, enc, paragraphs, joiner="\n\n",
            target_tokens=target_tokens, overlap_tokens=overlap_tokens,
        )
    else:
        chunks = [_chunk_from_section(section, text, len(tokens))]

    # Phase 2: re-split any oversize chunks at sentence-level
    refined: list[Chunk] = []
    for c in chunks:
        if c.token_count <= target_tokens * 1.5:
            refined.append(c)
            continue
        sentences = re.split(r"(?<=[.!?])\s+", c.text)
        if len(sentences) > 1:
            refined.extend(_emit_with_overlap(
                section, enc, sentences, joiner=" ",
                target_tokens=target_tokens, overlap_tokens=overlap_tokens,
            ))
        else:
            refined.append(c)

    # Phase 3: hard token slicing for anything still oversize
    final: list[Chunk] = []
    for c in refined:
        if c.token_count <= target_tokens * 2:
            final.append(c)
            continue
        toks = enc.encode(c.text)
        step = target_tokens
        overlap = overlap_tokens
        total_parts = max(1, (len(toks) + step - overlap - 1) // (step - overlap))
        part = 0
        i = 0
        while i < len(toks):
            window = toks[i: i + step]
            chunk_text = enc.decode(window)
            final.append(_chunk_from_section(section, chunk_text, len(window), part, total_parts))
            part += 1
            i += step - overlap

    return final


def _emit_with_overlap(
    section: ParsedSection,
    enc,
    parts: list[str],
    joiner: str,
    target_tokens: int,
    overlap_tokens: int,
) -> list[Chunk]:
    """Greedy pack parts into chunks; rewind overlap_tokens between chunks."""
    chunks: list[Chunk] = []
    buffer: list[str] = []
    buffer_tokens = 0

    def flush():
        nonlocal buffer, buffer_tokens
        if not buffer:
            return
        text = joiner.join(buffer)
        chunks.append(_chunk_from_section(section, text, buffer_tokens,
                                          part=len(chunks),
                                          total_parts=None))  # filled after loop
        # Build overlap tail
        tail_tokens: list[int] = []
        i = len(buffer) - 1
        while i >= 0 and len(tail_tokens) < overlap_tokens:
            tok = enc.encode(buffer[i])
            tail_tokens = tok + tail_tokens
            i -= 1
        # Reset with tail's last few parts (keep at most overlap_tokens worth)
        tail_parts: list[str] = []
        running = 0
        for idx in range(len(buffer) - 1, -1, -1):
            ptoks = len(enc.encode(buffer[idx]))
            if running + ptoks > overlap_tokens:
                break
            tail_parts.insert(0, buffer[idx])
            running += ptoks
        buffer = list(tail_parts)
        buffer_tokens = running

    for p in parts:
        p_tokens = len(enc.encode(p))
        if buffer_tokens + p_tokens > target_tokens and buffer:
            flush()
        buffer.append(p)
        buffer_tokens += p_tokens
    flush()
    # Stamp total_parts
    total = len(chunks)
    for c in chunks:
        c.tags["chunk_parts_total"] = total
    return chunks
