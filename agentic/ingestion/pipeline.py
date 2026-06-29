"""
End-to-end ingestion orchestrator.

Reads scan_exports/*.md and *.json, chunks, enriches with FinOps metadata,
embeds, and upserts to Qdrant. Designed to be:
    • Idempotent  — same scan_id replaces prior chunks
    • Observable  — returns a structured summary for the status endpoint
    • Optional    — guarded by AGENTIC_ENABLED + QDRANT_ENABLED
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from agentic.ingestion.chunker import chunk_sections
from agentic.ingestion.embedder import embed_batch
from agentic.ingestion.enricher import enrich
from agentic.ingestion.parser import parse_json, parse_markdown
from agentic.ingestion.qdrant_store import ensure_collection, upsert_chunks
from config.settings import get_settings
from utils.logger import get_logger

log = get_logger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
EXPORT_DIR = _PROJECT_ROOT / "scan_exports"

# Cached snapshot of the most recent ingestion outcome (in-memory)
_LAST_STATUS: dict[str, Any] = {"status": "never_run"}


# ── Result schema ────────────────────────────────────────────────────────────

@dataclass
class IngestionResult:
    scan_id: str
    sources: list[str] = field(default_factory=list)
    chunks_total: int = 0
    chunks_per_source: dict[str, int] = field(default_factory=dict)
    embedded_vectors: int = 0
    qdrant_upserted: int = 0
    qdrant_replaced: bool = False
    elapsed_seconds: float = 0.0
    started_at: str = ""
    finished_at: str = ""
    embeddings_provider: str = ""
    embeddings_model: str = ""
    error: Optional[str] = None
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ── File loaders ─────────────────────────────────────────────────────────────

def _resolve_scan_files(scan_id: Optional[str]) -> dict[str, Path]:
    """
    Resolve which export files to ingest.
      • If scan_id provided → look for azure_context_{scan_id}.md / azure_data_{scan_id}.json
      • Else fall back to the *_latest.* files (post-scan default)
    """
    if scan_id:
        candidates = {
            "markdown":    EXPORT_DIR / f"azure_context_{scan_id}.md",
            "json":        EXPORT_DIR / f"azure_data_{scan_id}.json",
            "ai_analysis": EXPORT_DIR / f"azure_ai_analysis_{scan_id}.json",
        }
    else:
        candidates = {
            "markdown":    EXPORT_DIR / "azure_context_latest.md",
            "json":        EXPORT_DIR / "azure_data_latest.json",
            "ai_analysis": EXPORT_DIR / "azure_ai_analysis_latest.json",
        }
    return {k: p for k, p in candidates.items() if p.exists()}


def _derive_scan_id_from_files(files: dict[str, Path]) -> str:
    """When the caller didn't pass a scan_id, derive one from the JSON file's meta."""
    js = files.get("json")
    if js and js.exists():
        try:
            data = json.loads(js.read_text(encoding="utf-8"))
            meta = data.get("meta", {})
            for key in ("scan_id", "generated_at"):
                if meta.get(key):
                    return str(meta[key])
        except Exception:
            pass
    # Fallback: timestamp
    return datetime.now(timezone.utc).strftime("scan-%Y%m%dT%H%M%SZ")


# ── Public API ───────────────────────────────────────────────────────────────

async def run_ingestion(
    *,
    scan_id: Optional[str] = None,
    tenant_id: Optional[str] = None,
    sources: Optional[list[str]] = None,
    replace_scan: bool = True,
) -> IngestionResult:
    """
    Run the full pipeline. Returns a structured result + caches it for /status.

    Parameters
    ----------
    scan_id      explicit scan ID (timestamp from generate_scan_report); auto-derived if None.
    tenant_id    Azure AD tenant of the scan owner — recorded in payload for filtered search.
    sources      subset of {"markdown","json","ai_analysis"}; default = all that exist.
    replace_scan when True, deletes prior points with this scan_id before upsert.
    """
    started = time.monotonic()
    started_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    files = _resolve_scan_files(scan_id)
    if sources:
        files = {k: v for k, v in files.items() if k in sources}

    if not files:
        result = IngestionResult(
            scan_id=scan_id or "unknown",
            started_at=started_iso,
            finished_at=started_iso,
            error="No scan export files found in scan_exports/ — run a scan first.",
        )
        _LAST_STATUS.update(asdict(result))
        return result

    sid = scan_id or _derive_scan_id_from_files(files)

    result = IngestionResult(
        scan_id=sid,
        started_at=started_iso,
        sources=sorted(files.keys()),
    )

    try:
        # Step 1 — parse + chunk + enrich (sync, fast)
        # NB: we defer ensure_collection until AFTER embedding so we know the
        # actual dimensionality and can recreate the collection if a different
        # embedding provider was selected this run.
        from agentic.ingestion.enricher import EnrichedChunk  # for typing
        all_enriched: list[EnrichedChunk] = []

        for source, path in files.items():
            raw = path.read_text(encoding="utf-8")
            if source == "markdown":
                sections = parse_markdown(raw)
            else:
                sections = parse_json(raw)
            chunks = chunk_sections(sections)
            enriched = enrich(
                chunks,
                scan_id=sid,
                source=source,
                tenant_id=tenant_id,
                generated_at=started_iso,
                extra={"file": path.name},
            )
            all_enriched.extend(enriched)
            result.chunks_per_source[source] = len(enriched)
            log.info(
                "ingestion.source.parsed",
                source=source, file=path.name,
                sections=len(sections), chunks=len(chunks),
            )

        result.chunks_total = len(all_enriched)

        if not all_enriched:
            result.warnings.append("Parsing produced 0 chunks — files may be empty.")
            return _finalize(result, started)

        # Step 2 — embed
        texts = [ec.chunk.text for ec in all_enriched]
        emb = await embed_batch(texts)
        result.embedded_vectors = len(emb.vectors)
        result.embeddings_provider = emb.provider
        result.embeddings_model = emb.model

        # Step 3 — ensure collection (auto-recreates if dim differs)
        ensure_collection(expected_dim=emb.dim)
        if emb.dim and emb.dim != get_settings().qdrant_vector_size:
            result.warnings.append(
                f"Embedding dim {emb.dim} != QDRANT_VECTOR_SIZE setting "
                f"{get_settings().qdrant_vector_size}. Collection was recreated. "
                "Update .env to keep settings consistent."
            )

        # Step 4 — upsert
        upsert_summary = upsert_chunks(all_enriched, emb.vectors, replace_scan=replace_scan)
        result.qdrant_upserted = upsert_summary["upserted"]
        result.qdrant_replaced = upsert_summary["replaced"]

        log.info(
            "ingestion.pipeline.done",
            scan_id=sid, chunks=result.chunks_total, upserted=result.qdrant_upserted,
        )

        # Step 5 — optionally build the Enterprise Knowledge Layer (Phase 3).
        # Fully feature-flagged. Failures here NEVER fail the ingestion.
        try:
            from agentic.config import is_agentic_enabled
            if is_agentic_enabled() and getattr(
                get_settings(), "knowledge_auto_build_after_ingest", False
            ):
                from agentic.knowledge.pipeline import run_after_ingest
                kr = await run_after_ingest(sid)
                result.warnings.append(
                    f"Knowledge layer built: resources={kr.resources_processed}, "
                    f"edges={kr.relationships}, recs={kr.recommendations}, "
                    f"error={kr.error or 'none'}"
                )
                log.info(
                    "ingestion.knowledge_build_done",
                    scan_id=sid, resources=kr.resources_processed,
                    edges=kr.relationships, recs=kr.recommendations,
                    error=kr.error,
                )
        except Exception as kexc:
            log.warning("ingestion.knowledge_build_failed", error=str(kexc)[:300])
            result.warnings.append(f"Knowledge layer auto-build failed: {kexc}")

    except Exception as exc:
        log.exception("ingestion.pipeline.failed", error=str(exc))
        result.error = f"{type(exc).__name__}: {exc}"

    return _finalize(result, started)


def _finalize(result: IngestionResult, started_at: float) -> IngestionResult:
    result.elapsed_seconds = round(time.monotonic() - started_at, 2)
    result.finished_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    _LAST_STATUS.clear()
    _LAST_STATUS.update(result.to_dict())
    return result


def last_status() -> dict[str, Any]:
    """Return the most recent ingestion outcome (or {'status': 'never_run'})."""
    return dict(_LAST_STATUS)
