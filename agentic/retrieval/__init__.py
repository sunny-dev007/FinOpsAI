"""
Enterprise Hybrid Retrieval Engine (Phase 4).

Public entry points:
    run_retrieval   — full pipeline
    last_status     — most recent run snapshot
    global_metrics  — cumulative counters
"""

from __future__ import annotations

from agentic.retrieval.metrics import global_metrics
from agentic.retrieval.pipeline import last_status, run_retrieval
from agentic.retrieval.rrf import reciprocal_rank_fusion

__all__ = [
    "VERSION",
    "run_retrieval",
    "last_status",
    "global_metrics",
    "reciprocal_rank_fusion",
]

VERSION = "0.4.0"
