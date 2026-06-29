"""
Retrieval metrics — in-process counters and per-run snapshots.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from agentic.retrieval.models import RetrievalMetricsSnapshot


@dataclass
class _GlobalMetrics:
    total_runs: int = 0
    total_errors: int = 0
    total_hits: int = 0
    leg_counts: dict[str, int] = field(default_factory=lambda: {
        "vector": 0, "keyword": 0, "sql": 0, "graph": 0,
    })

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_runs": self.total_runs,
            "total_errors": self.total_errors,
            "total_hits": self.total_hits,
            "leg_counts": dict(self.leg_counts),
        }


_GLOBAL = _GlobalMetrics()


def global_metrics() -> dict[str, Any]:
    """Return cumulative retrieval metrics (process lifetime)."""
    return _GLOBAL.to_dict()


def record_run(snapshot: RetrievalMetricsSnapshot, *, error: bool = False) -> None:
    _GLOBAL.total_runs += 1
    if error:
        _GLOBAL.total_errors += 1
    _GLOBAL.total_hits += snapshot.fused_hits
    for leg in snapshot.legs_used:
        _GLOBAL.leg_counts[leg] = _GLOBAL.leg_counts.get(leg, 0) + 1


class RetrievalTimer:
    """Context manager for elapsed_seconds on RetrievalMetricsSnapshot."""

    def __init__(self, metrics: RetrievalMetricsSnapshot):
        self._metrics = metrics
        self._start = 0.0

    def __enter__(self) -> RetrievalMetricsSnapshot:
        self._start = time.monotonic()
        return self._metrics

    def __exit__(self, *_) -> None:
        self._metrics.elapsed_seconds = round(time.monotonic() - self._start, 3)
