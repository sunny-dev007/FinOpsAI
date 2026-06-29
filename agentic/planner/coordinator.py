"""
Parallel execution coordinator — runs independent plan tasks concurrently.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, Callable, Awaitable

from agentic.planner.models import PlanTask
from agentic.planner.task_graph import TaskGraph, TaskHandler
from utils.logger import get_logger

log = get_logger(__name__)


async def execute_plan(
    graph: TaskGraph,
    handlers: dict[str, TaskHandler],
    *,
    max_parallel: int = 8,
) -> None:
    """
    Execute tasks in dependency order, running ready tasks in parallel batches.

    Handlers are keyed by ``task.capability`` (e.g. ``retrieve_vector``).
    """
    while not graph.is_finished():
        ready = graph.ready_tasks()
        if not ready:
            # Mark stuck pending tasks as failed
            for t in graph.tasks.values():
                if t.status == "pending":
                    t.status = "failed"
                    t.error = "dependency_failed_or_cycle"
            break

        batch = ready[:max_parallel]
        await _run_batch(batch, handlers)


async def _run_batch(tasks: list[PlanTask], handlers: dict[str, TaskHandler]) -> None:
    async def _one(task: PlanTask) -> None:
        handler = handlers.get(task.capability)
        if handler is None:
            task.status = "skipped"
            task.result_summary = {"reason": f"no handler for {task.capability}"}
            return
        task.status = "running"
        started = time.monotonic()
        try:
            await handler(task)
            task.status = "complete"
        except Exception as exc:
            task.status = "failed"
            task.error = f"{type(exc).__name__}: {exc}"
            log.warning(
                "planner.task.failed",
                task_id=task.id,
                capability=task.capability,
                error=str(exc)[:200],
            )
        task.elapsed_ms = round((time.monotonic() - started) * 1000, 1)

    await asyncio.gather(*[_one(t) for t in tasks])
