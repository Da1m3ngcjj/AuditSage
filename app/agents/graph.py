from __future__ import annotations

import logging
from typing import Any

from langgraph.graph import END, START, StateGraph

from app.agents.nodes import GraphNodes
from app.agents.state import AuditState
from app.config import Settings
from app.db import Database


logger = logging.getLogger(__name__)


def _route_after_classify(state: AuditState) -> str:
    return "decompose_task" if state.get("task_type") == "complex" else "retrieve_standards"


def _route_after_plan(state: AuditState) -> str:
    return END if state.get("cancelled") else "dispatch"


def _route_after_dispatch(state: AuditState) -> str:
    return "await_plan_confirmation" if state.get("dispatch_error") else "retrieve_standards"


def _route_after_retrieve(state: AuditState) -> str:
    return "run_procedure" if state.get("task_type") == "complex" else "review_simple"


def _route_after_procedure_review(state: AuditState) -> str:
    decision = state.get("procedure_decision")
    if decision == "retry":
        return "retry"
    if decision == "advance":
        return "advance_procedure"
    return "human_gate"


def _route_after_advance(state: AuditState) -> str:
    return "aggregate" if state.get("procedures_done") else "retrieve_standards"


def _route_after_review(state: AuditState) -> str:
    if state.get("will_retry"):
        return "retry"
    if state.get("needs_human"):
        return "human_gate"
    return "summarize"


def _route_after_retry(state: AuditState) -> str:
    return "retrieve_standards"


def _route_after_human(state: AuditState) -> str:
    action = state.get("human_action")
    if action == "rerun":
        return "retrieve_standards"
    if action == "resolve":
        return "summarize"
    return END


def build_graph(
    db: Database,
    settings: Settings,
    checkpointer: Any,
    specialists: dict[str, Any] | None = None,
):
    nodes = GraphNodes(db, settings, specialists)
    builder = StateGraph(AuditState)
    builder.add_node("receive_report", nodes.receive_report)
    builder.add_node("classify_intent", nodes.classify_intent)
    builder.add_node("decompose_task", nodes.decompose_task)
    builder.add_node("await_plan_confirmation", nodes.await_plan_confirmation)
    builder.add_node("retrieve_standards", nodes.retrieve_standards)
    builder.add_node("dispatch", nodes.dispatch)
    builder.add_node("run_procedure", nodes.run_procedure)
    builder.add_node("review_procedure", nodes.review_procedure)
    builder.add_node("advance_procedure", nodes.advance_procedure)
    builder.add_node("aggregate", nodes.aggregate)
    builder.add_node("cross_foot", nodes.cross_foot)
    builder.add_node("review_simple", nodes.review_simple)
    builder.add_node("review_task", nodes.review_task)
    builder.add_node("retry", nodes.retry)
    builder.add_node("human_gate", nodes.human_gate)
    builder.add_node("summarize", nodes.summarize)

    builder.add_edge(START, "receive_report")
    builder.add_edge("receive_report", "classify_intent")
    builder.add_conditional_edges("classify_intent", _route_after_classify)
    builder.add_edge("decompose_task", "await_plan_confirmation")
    builder.add_conditional_edges("await_plan_confirmation", _route_after_plan)
    builder.add_conditional_edges("dispatch", _route_after_dispatch)
    builder.add_conditional_edges("retrieve_standards", _route_after_retrieve)
    builder.add_edge("run_procedure", "review_procedure")
    builder.add_conditional_edges("review_procedure", _route_after_procedure_review)
    builder.add_conditional_edges("advance_procedure", _route_after_advance)
    builder.add_edge("aggregate", "cross_foot")
    builder.add_edge("cross_foot", "review_task")
    builder.add_conditional_edges("review_simple", _route_after_review)
    builder.add_conditional_edges("review_task", _route_after_review)
    builder.add_conditional_edges("retry", _route_after_retry)
    builder.add_conditional_edges("human_gate", _route_after_human)
    builder.add_edge("summarize", END)
    return builder.compile(checkpointer=checkpointer)


class GraphRuntime:
    def __init__(self, db: Database, settings: Settings, specialists: dict[str, Any] | None = None):
        self.db = db
        self.settings = settings
        self.specialists = specialists
        self.graph = None
        self._checkpointer_cm: Any = None
        self.checkpointer_name = "memory"

    async def start(self) -> None:
        checkpointer = None
        checkpoint_path = self.settings.data_dir / "checkpoints.db"
        try:
            from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
            self._checkpointer_cm = AsyncSqliteSaver.from_conn_string(str(checkpoint_path))
            checkpointer = await self._checkpointer_cm.__aenter__()
            self.checkpointer_name = "sqlite"
        except Exception as exc:
            logger.warning("SQLite checkpointer unavailable, using memory: %s", exc)
            from langgraph.checkpoint.memory import MemorySaver
            checkpointer = MemorySaver()
        self.graph = build_graph(self.db, self.settings, checkpointer, self.specialists)

    async def close(self) -> None:
        if self._checkpointer_cm is not None:
            await self._checkpointer_cm.__aexit__(None, None, None)
