from __future__ import annotations

import asyncio
import logging
from typing import Any

from langgraph.types import Command

from app.agents.graph import GraphRuntime
from app.db import Database, utcnow


logger = logging.getLogger(__name__)


class TaskRunner:
    def __init__(self, runtime: GraphRuntime, db: Database):
        self.runtime = runtime
        self.db = db
        self._locks: dict[str, asyncio.Lock] = {}

    def _lock(self, task_id: str) -> asyncio.Lock:
        if task_id not in self._locks:
            self._locks[task_id] = asyncio.Lock()
        return self._locks[task_id]

    def _config(self, task_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": task_id}}

    async def run_initial(self, task_id: str, engagement_id: str, message: str) -> dict[str, Any]:
        async with self._lock(task_id):
            try:
                result = await self.runtime.graph.ainvoke({
                    "task_id": task_id,
                    "engagement_id": engagement_id,
                    "message": message,
                }, self._config(task_id))
                return result
            except Exception as exc:
                self._fail(task_id, exc)
                return {"error": str(exc)}

    async def resume(self, task_id: str, value: dict[str, Any]) -> dict[str, Any]:
        async with self._lock(task_id):
            try:
                return await self.runtime.graph.ainvoke(Command(resume=value), self._config(task_id))
            except Exception as exc:
                self._fail(task_id, exc)
                return {"error": str(exc)}

    def spawn_initial(self, task_id: str, engagement_id: str, message: str) -> asyncio.Task:
        return asyncio.create_task(self.run_initial(task_id, engagement_id, message))

    def spawn_resume(self, task_id: str, value: dict[str, Any]) -> asyncio.Task:
        return asyncio.create_task(self.resume(task_id, value))

    def _fail(self, task_id: str, exc: Exception) -> None:
        logger.exception("task %s failed", task_id)
        task = self.db.fetchone("SELECT * FROM audit_tasks WHERE id = ?", (task_id,))
        if task is None:
            return
        self.db.update("audit_tasks", task_id, {
            "status": "failed",
            "error": str(exc),
            "updated_at": utcnow(),
            "completed_at": utcnow(),
        })
        self.db.append_event(
            engagement_id=task["engagement_id"],
            task_id=task_id,
            actor="system",
            event_type="task.failed",
            payload={"error": str(exc)},
        )
