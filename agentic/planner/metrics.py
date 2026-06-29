"""
Planner metrics — per-run snapshots and cumulative counters.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from agentic.planner.models import PlannerMetricsSnapshot


@dataclass
class _GlobalPlannerMetrics:
    total_runs: int = 0
    total_errors: int = 0
    total_plans: int = 0
    domain_counts: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_runs": self.total_runs,
            "total_errors": self.total_errors,
            "total_plans": self.total_plans,
            "domain_counts": dict(self.domain_counts),
        }


_GLOBAL = _GlobalPlannerMetrics()


def global_metrics() -> dict[str, Any]:
    return _GLOBAL.to_dict()


def record_run(snapshot: PlannerMetricsSnapshot, *, domain: str, error: bool = False) -> None:
    _GLOBAL.total_runs += 1
    _GLOBAL.total_plans += 1
    if error:
        _GLOBAL.total_errors += 1
    _GLOBAL.domain_counts[domain] = _GLOBAL.domain_counts.get(domain, 0) + 1
