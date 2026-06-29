"""
Planner Agent (Phase 5) — orchestrates retrieval for enterprise Q&A.

Sits between user requests and the Hybrid Retrieval Engine. Does NOT use MCP.
"""

from __future__ import annotations

from agentic.planner.metrics import global_metrics
from agentic.planner.pipeline import last_status, run_planner, build_plan_only
from agentic.planner.classifier import all_domains, classify_request

__all__ = [
    "VERSION",
    "run_planner",
    "build_plan_only",
    "last_status",
    "global_metrics",
    "classify_request",
    "all_domains",
]

VERSION = "0.5.0"
