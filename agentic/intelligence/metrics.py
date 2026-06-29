"""
Continuous Intelligence metrics.
"""

from __future__ import annotations

import threading
from typing import Any

_lock = threading.Lock()
_METRICS: dict[str, Any] = {
    "comparisons_total": 0,
    "snapshots_captured": 0,
    "trend_runs": 0,
    "lifecycle_events": 0,
    "last_error": None,
}


def record_snapshot() -> None:
    with _lock:
        _METRICS["snapshots_captured"] += 1


def record_comparison() -> None:
    with _lock:
        _METRICS["comparisons_total"] += 1


def record_trends() -> None:
    with _lock:
        _METRICS["trend_runs"] += 1


def record_lifecycle(count: int) -> None:
    with _lock:
        _METRICS["lifecycle_events"] += count


def record_error(msg: str) -> None:
    with _lock:
        _METRICS["last_error"] = msg


def global_metrics() -> dict[str, Any]:
    with _lock:
        return dict(_METRICS)


def reset_metrics() -> None:
    with _lock:
        _METRICS.clear()
        _METRICS.update({
            "comparisons_total": 0,
            "snapshots_captured": 0,
            "trend_runs": 0,
            "lifecycle_events": 0,
            "last_error": None,
        })
