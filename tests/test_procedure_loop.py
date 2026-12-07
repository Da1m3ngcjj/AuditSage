from __future__ import annotations

import asyncio
import json
from typing import Any

from app.agents.graph import GraphRuntime
from app.db import Database, new_id, utcnow
from app.services.task_runner import TaskRunner
from app.specialists.base import SpecialistContext, SpecialistResult


def _create_task(db: Database, engagement_id: str, message: str) -> str:
    task_id = new_id("task")
    now = utcnow()
    db.insert("audit_tasks", {
        "id": task_id,
        "engagement_id": engagement_id,
        "message": message,
        "status": "received",
        "created_at": now,
        "updated_at": now,
    })
    db.append_event(
        engagement_id=engagement_id,
        task_id=task_id,
        actor="human",
        event_type="task.created",
        payload={"message": message},
    )
    return task_id


def _task(db: Database, task_id: str) -> dict[str, Any]:
    return db.fetchone("SELECT * FROM audit_tasks WHERE id = ?", (task_id,))


def _plan(*specialists: str) -> dict[str, Any]:
    procedures = []
    for index, specialist in enumerate(specialists, start=1):
        objective = "测试函证范围与账户覆盖" if index % 2 else "测试回函差异与替代程序"
        procedures.append({
            "id": f"proc_{index}",
            "specialist": specialist,
            "objective": objective,
        })
    return {"plan_version": 1, "procedures": procedures, "human_confirmation_required": True}


class RecordingSpecialist:
    def __init__(self, name: str):
        self.name = name
        self.area = f"测试领域 {name}"
        self.calls: list[int] = []

    def plan(self, intent: dict[str, Any], engagement: dict[str, Any]) -> list[dict[str, Any]]:
        return []

    def execute(self, ctx: SpecialistContext) -> SpecialistResult:
        self.calls.append(ctx.attempt)
        return SpecialistResult(
            status="succeeded",
            summary=f"{self.name} 第 {ctx.attempt} 次执行完成",
            result_json={"attempt": ctx.attempt},
        )

    def review(self, ctx: SpecialistContext, result: SpecialistResult) -> list[dict[str, Any]]:
        return []


class FlakySpecialist(RecordingSpecialist):
    def review(self, ctx: SpecialistContext, result: SpecialistResult) -> list[dict[str, Any]]:
        if ctx.attempt == 0:
            return [{
                "source": "rule",
                "code": "FAKE_RETRYABLE",
                "severity": "blocking",
                "message": "模拟可重试错误",
                "evidence_ref": f"specialist:{self.name}",
                "procedure_id": ctx.procedure["id"],
                "retryable": True,
            }]
        return []


class NonRetryableSpecialist(RecordingSpecialist):
    def review(self, ctx: SpecialistContext, result: SpecialistResult) -> list[dict[str, Any]]:
        return [{
            "source": "rule",
            "code": "FAKE_NON_RETRYABLE",
            "severity": "blocking",
            "message": "模拟数据错误",
            "evidence_ref": f"specialist:{self.name}",
            "procedure_id": ctx.procedure["id"],
            "retryable": False,
        }]


def _run_plan(environment, monkeypatch, specialists: dict[str, Any], plan: dict[str, Any], confirm: bool = True):
    settings, db = environment
    monkeypatch.setattr("app.agents.nodes.plan_rules", lambda intent: plan)
    message = "执行函证程序。"
    task_id = _create_task(db, settings.default_engagement_id, message)

    async def scenario():
        runtime = GraphRuntime(db, settings, specialists=specialists)
        await runtime.start()
        runner = TaskRunner(runtime, db)
        try:
            await runner.run_initial(task_id, settings.default_engagement_id, message)
            if confirm and _task(db, task_id)["status"] == "awaiting_plan_confirmation":
                await runner.resume(task_id, {"action": "confirm"})
        finally:
            await runtime.close()

    asyncio.run(scenario())
    return task_id


def test_two_specialists_run_sequentially_then_aggregate(environment, monkeypatch):
    settings, db = environment
    first = RecordingSpecialist("fake_first")
    second = RecordingSpecialist("fake_second")
    task_id = _run_plan(
        environment,
        monkeypatch,
        {"fake_first": first, "fake_second": second},
        _plan("fake_first", "fake_second"),
    )

    task = _task(db, task_id)
    assert task["status"] == "awaiting_sheet_confirmation"
    assert first.calls == [0]
    assert second.calls == [0]
    assert json.loads(task["review_json"])["decision"] == "pass"

    procedures = db.fetchall("SELECT id, specialist, status FROM audit_procedures WHERE task_id = ? ORDER BY order_index", (task_id,))
    assert [(row["specialist"], row["status"]) for row in procedures] == [
        ("fake_first", "passed"),
        ("fake_second", "passed"),
    ]
    runs = db.fetchall(
        "SELECT actor FROM agent_runs WHERE task_id = ? AND node = 'run_procedure' ORDER BY started_at",
        (task_id,),
    )
    assert [row["actor"] for row in runs] == ["fake_first", "fake_second"]
    assert db.fetchone("SELECT COUNT(*) AS n FROM procedure_results WHERE procedure_id IN (?, ?)", ("proc_1", "proc_2"))["n"] == 2
    events = [row["event_type"] for row in db.list_events(task_id)]
    assert "procedures.completed" in events
    assert "retry.triggered" not in events


def test_only_failed_procedure_is_retried(environment, monkeypatch):
    settings, db = environment
    stable = RecordingSpecialist("fake_stable")
    flaky = FlakySpecialist("fake_flaky")
    task_id = _run_plan(
        environment,
        monkeypatch,
        {"fake_stable": stable, "fake_flaky": flaky},
        _plan("fake_stable", "fake_flaky"),
    )

    task = _task(db, task_id)
    assert task["status"] == "awaiting_sheet_confirmation"
    assert task["auto_retry_count"] == 1
    assert stable.calls == [0]
    assert flaky.calls == [0, 1]
    assert json.loads(task["review_json"])["decision"] == "pass"

    attempts = db.fetchall(
        "SELECT procedure_id, attempt, status FROM procedure_results ORDER BY created_at",
    )
    assert [(row["procedure_id"], row["attempt"], row["status"]) for row in attempts] == [
        ("proc_1", 0, "succeeded"),
        ("proc_2", 0, "succeeded"),
        ("proc_2", 1, "succeeded"),
    ]
    retries = [
        row for row in db.list_events(task_id)
        if row["event_type"] == "retry.triggered"
    ]
    assert len(retries) == 1
    assert retries[0]["payload"]["procedure_retry_targets"] == ["proc_2"]


def test_unknown_specialist_plan_is_rejected_before_execution(environment, monkeypatch):
    settings, db = environment
    known = RecordingSpecialist("fake_known")
    task_id = _run_plan(
        environment,
        monkeypatch,
        {"fake_known": known},
        _plan("fake_known", "missing_specialist"),
    )

    task = _task(db, task_id)
    assert task["status"] == "awaiting_plan_confirmation"
    assert known.calls == []
    assert db.fetchone("SELECT COUNT(*) AS n FROM audit_procedures WHERE task_id = ?", (task_id,))["n"] == 0
    assert db.fetchone("SELECT COUNT(*) AS n FROM agent_runs WHERE task_id = ? AND node = 'run_procedure'", (task_id,))["n"] == 0
    events = db.list_events(task_id)
    rejected = [row for row in events if row["event_type"] == "plan.rejected"]
    assert rejected
    assert any("missing_specialist" in error for error in rejected[-1]["payload"]["errors"])


def test_non_retryable_failure_escalates_without_retry(environment, monkeypatch):
    settings, db = environment
    specialist = NonRetryableSpecialist("fake_non_retryable")
    task_id = _run_plan(
        environment,
        monkeypatch,
        {"fake_non_retryable": specialist},
        _plan("fake_non_retryable"),
    )

    task = _task(db, task_id)
    assert task["status"] == "awaiting_human"
    assert task["auto_retry_count"] == 0
    assert specialist.calls == [0]
    review = json.loads(task["review_json"])
    assert review["decision"] == "fail"
    assert review["needs_human"] is True
    findings = db.fetchall("SELECT code, retryable FROM findings WHERE task_id = ?", (task_id,))
    assert findings == [{"code": "FAKE_NON_RETRYABLE", "retryable": 0}]
    events = [row["event_type"] for row in db.list_events(task_id)]
    assert "retry.triggered" not in events
    assert "human.required" in events


def test_second_task_with_same_plan_ids_dispatches(environment, monkeypatch):
    settings, db = environment
    first_task = _run_plan(
        environment,
        monkeypatch,
        {"fake_repeat": RecordingSpecialist("fake_repeat")},
        _plan("fake_repeat"),
    )
    assert _task(db, first_task)["status"] == "awaiting_sheet_confirmation"

    second = RecordingSpecialist("fake_repeat")
    second_task = _run_plan(
        environment,
        monkeypatch,
        {"fake_repeat": second},
        _plan("fake_repeat"),
    )
    assert second.calls == [0]
    assert _task(db, second_task)["status"] == "awaiting_sheet_confirmation"
    ids = [
        row["id"]
        for row in db.fetchall(
            "SELECT id FROM audit_procedures WHERE task_id = ?",
            (second_task,),
        )
    ]
    assert len(ids) == 1
    assert ids[0].startswith("proc_1_")
