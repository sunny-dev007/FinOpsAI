"""
Recommendation engine metrics.
"""

from __future__ import annotations

import threading
from typing import Any

_lock = threading.Lock()
_METRICS: dict[str, Any] = {
    "runs_total": 0,
    "recommendations_generated": 0,
    "last_count": 0,
    "last_error": None,
}


def record_run(*, count: int, error: str | None = None) -> None:
    with _lock:
        _METRICS["runs_total"] += 1
        _METRICS["recommendations_generated"] += count
        _METRICS["last_count"] = count
        if error:
            _METRICS["last_error"] = error


def global_metrics() -> dict[str, Any]:
    with _lock:
        return dict(_METRICS)


def reset_metrics() -> None:
    with _lock:
        _METRICS.clear()
        _METRICS.update({
            "runs_total": 0,
            "recommendations_generated": 0,
            "last_count": 0,
            "last_error": None,
        })
