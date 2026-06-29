"""
MCP Gateway cumulative metrics — in-process counters for health endpoints.
"""

from __future__ import annotations

import threading
from typing import Any

_lock = threading.Lock()
_METRICS: dict[str, Any] = {
    "invocations_total": 0,
    "invocations_success": 0,
    "invocations_failed": 0,
    "retries_total": 0,
    "by_tool": {},
    "by_adapter": {},
    "last_error": None,
}


def record_invoke(
    *,
    tool: str,
    adapter: str,
    success: bool,
    elapsed_ms: float,
    retries: int = 0,
    error: str | None = None,
) -> None:
    with _lock:
        _METRICS["invocations_total"] += 1
        if success:
            _METRICS["invocations_success"] += 1
        else:
            _METRICS["invocations_failed"] += 1
            _METRICS["last_error"] = error
        _METRICS["retries_total"] += retries
        bt = _METRICS["by_tool"].setdefault(tool, {"ok": 0, "fail": 0, "ms_total": 0.0})
        ba = _METRICS["by_adapter"].setdefault(adapter, {"ok": 0, "fail": 0})
        if success:
            bt["ok"] += 1
            ba["ok"] += 1
        else:
            bt["fail"] += 1
            ba["fail"] += 1
        bt["ms_total"] = round(bt.get("ms_total", 0) + elapsed_ms, 2)


def global_metrics() -> dict[str, Any]:
    with _lock:
        return dict(_METRICS)


def reset_metrics() -> None:
    """Test helper."""
    with _lock:
        _METRICS.clear()
        _METRICS.update({
            "invocations_total": 0,
            "invocations_success": 0,
            "invocations_failed": 0,
            "retries_total": 0,
            "by_tool": {},
            "by_adapter": {},
            "last_error": None,
        })
