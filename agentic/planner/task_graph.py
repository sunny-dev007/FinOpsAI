"""
Task graph — DAG representation and topological grouping for parallel execution.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Callable, Awaitable

from agentic.planner.models import PlanTask, TaskStatus

TaskHandler = Callable[[PlanTask], Awaitable[None]]


class TaskGraph:
    """Directed acyclic graph of planner tasks."""

    def __init__(self, tasks: list[PlanTask]):
        self.tasks = {t.id: t for t in tasks}
        self._validate_acyclic()

    def _validate_acyclic(self) -> None:
        visited: set[str] = set()
        stack: set[str] = set()

        def visit(nid: str) -> None:
            if nid in stack:
                raise ValueError(f"Cycle detected at task {nid}")
            if nid in visited:
                return
            stack.add(nid)
            node = self.tasks.get(nid)
            if node:
                for dep in node.depends_on:
                    visit(dep)
            stack.remove(nid)
            visited.add(nid)

        for tid in self.tasks:
            visit(tid)

    def ready_tasks(self) -> list[PlanTask]:
        """Tasks whose dependencies are all complete."""
        ready: list[PlanTask] = []
        for task in self.tasks.values():
            if task.status not in {"pending"}:
                continue
            if all(
                self.tasks[d].status == "complete"
                for d in task.depends_on
                if d in self.tasks
            ):
                ready.append(task)
        return ready

    def is_finished(self) -> bool:
        return all(t.status in {"complete", "failed", "skipped"} for t in self.tasks.values())

    def by_parallel_group(self, tasks: list[PlanTask]) -> dict[str | None, list[PlanTask]]:
        groups: dict[str | None, list[PlanTask]] = defaultdict(list)
        for t in tasks:
            groups[t.parallel_group].append(t)
        return dict(groups)
