from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from openpyxl import load_workbook

from app.agents.graph import GraphRuntime
from app.config import Settings
from app.db import Database, new_id, utcnow
from app.mcp_client import collect_bank_confirmation, reset_bank_mock
from app.rag.retriever import query_supported, retrieve
from app.services.bootstrap import seed_all
from app.services.prompt_sheets import confirm_sheet, export_sheet, get_sheet, save_sheet
from app.services.task_runner import TaskRunner


SECTION_KEYS = [
    "engagement_info",
    "objective_criteria",
    "procedures_evidence",
    "findings",
    "pending",
    "conclusion",
    "reviewer",
]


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


def _task(db: Database, task_id: str) -> dict:
    return db.fetchone("SELECT * FROM audit_tasks WHERE id = ?", (task_id,))


def _events(db: Database, task_id: str) -> list[str]:
    return [row["event_type"] for row in db.list_events(task_id)]


async def _runner(settings, db: Database) -> tuple[GraphRuntime, TaskRunner]:
    runtime = GraphRuntime(db, settings)
    await runtime.start()
    return runtime, TaskRunner(runtime, db)


def test_retrieval_golden_queries(environment):
    _, db = environment

    confirmation_hits = {hit["chunk_id"] for hit in retrieve(db, "银行函证应覆盖哪些账户？", top_k=8)}
    assert "CSA-1312-2010-007" in confirmation_hits

    workpaper_hits = {
        hit["chunk_id"]
        for hit in retrieve(db, "审计工作底稿应让有经验专业人士了解什么？", top_k=8)
    }
    assert "CSA-1131-2022-010" in workpaper_hits

    assert query_supported("最新可持续披露准则对水风险的要求") is False


def test_simple_task_citations_export_and_audit_trail(environment):
    settings, db = environment
    message = "银行函证应覆盖哪些账户？审计工作底稿需要记录什么？"
    task_id = _create_task(db, settings.default_engagement_id, message)

    async def scenario():
        runtime, runner = await _runner(settings, db)
        try:
            await runner.run_initial(task_id, settings.default_engagement_id, message)
        finally:
            await runtime.close()

    asyncio.run(scenario())

    task = _task(db, task_id)
    assert task["status"] == "awaiting_sheet_confirmation"
    assert task["type"] == "simple"
    assert task["auto_retry_count"] == 0
    intent = json.loads(task["intent_json"])
    assert intent["confidence"] >= 0.8
    assert db.fetchone(
        "SELECT COUNT(*) AS n FROM agent_runs WHERE task_id = ? AND node = 'bank_specialist'",
        (task_id,),
    )["n"] == 0

    citations = json.loads(task["citations_json"])
    chunk_ids = {item["chunk_id"] for item in citations}
    assert {"CSA-1312-2010-007", "CSA-1131-2022-010"} <= chunk_ids

    sheet = get_sheet(db, task_id)
    assert [section["key"] for section in sheet["sections"]] == SECTION_KEYS
    assert sheet["status"] == "awaiting_confirmation"

    confirmed = confirm_sheet(db, sheet)
    assert confirmed["status"] == "confirmed"
    result = export_sheet(db, settings.data_dir, settings.default_engagement_id, confirmed)
    assert result["xlsx_path"].endswith(".xlsx")

    workbook = load_workbook(result["xlsx_path"])
    assert workbook.sheetnames == ["审计工作底稿提示单", "准则引用", "发现与待补"]
    workpaper = workbook["审计工作底稿提示单"]
    titles = [workpaper.cell(row=row, column=1).value for row in range(5, 12)]
    assert titles == [section["title"] for section in confirmed["sections"]]
    citation_rows = list(workbook["准则引用"].iter_rows(min_row=2, values_only=True))
    assert any(row[0] and "CSA-1312" in row[0] for row in citation_rows)
    assert any(row[0] and "CSA-1131" in row[0] for row in citation_rows)

    events = _events(db, task_id)
    for event_type in ("task.created", "retrieval.finished", "review.passed"):
        assert event_type in events


def test_complex_task_retry_explains_difference(environment):
    settings, db = environment
    message = "对华信精密 2025 年度实施银行函证程序。"
    task_id = _create_task(db, settings.default_engagement_id, message)

    async def scenario():
        runtime, runner = await _runner(settings, db)
        try:
            await runner.run_initial(task_id, settings.default_engagement_id, message)
            assert _task(db, task_id)["status"] == "awaiting_plan_confirmation"
            await runner.resume(task_id, {"action": "confirm"})
        finally:
            await runtime.close()

    asyncio.run(scenario())

    task = _task(db, task_id)
    assert task["status"] == "awaiting_sheet_confirmation"
    assert task["auto_retry_count"] == 1
    assert task["human_rerun_count"] == 0

    review = json.loads(task["review_json"])
    assert review["decision"] == "pass"
    findings = db.fetchall("SELECT code, severity FROM findings WHERE task_id = ?", (task_id,))
    codes = {row["code"] for row in findings}
    assert "CROSS_FOOT_JOURNAL_CCB" in codes
    assert "BANK_DIFF_EXPLAINED_ba_002" in codes
    assert "BANK_NO_RESPONSE_ba_003" in codes
    assert all(row["severity"] != "blocking" for row in findings)

    citations = json.loads(task["citations_json"])
    chunk_ids = {item["chunk_id"] for item in citations}
    assert {"CSA-1312-2010-007", "CSA-1312-2010-014"} <= chunk_ids

    difference = db.fetchone(
        "SELECT procedure_id, amount, retryable FROM findings WHERE task_id = ? AND code = 'BANK_DIFF_EXPLAINED_ba_002'",
        (task_id,),
    )
    assert difference == {"procedure_id": "proc_1", "amount": -50000.0, "retryable": 0}
    subagent = db.fetchone(
        "SELECT procedure_id, specialist FROM subagent_results WHERE task_id = ? ORDER BY created_at DESC LIMIT 1",
        (task_id,),
    )
    assert subagent == {"procedure_id": "proc_1", "specialist": "bank_confirmation"}

    sheet = get_sheet(db, task_id)
    body = {section["key"]: section["body"] for section in sheet["sections"]}
    assert "-50,000.00" in body["findings"]
    assert "扣收贷款利息" in body["findings"]
    assert "企业日记账尚未入账" in body["findings"]
    assert "doc:bank_statement_ccb" in body["findings"]
    assert "调整建议" in body["findings"]
    assert "ba_003" in body["pending"]
    assert "核对招行对账单" in body["pending"]

    events = _events(db, task_id)
    for event_type in ("plan.confirmed", "tool.called", "review.failed", "retry.triggered", "review.passed"):
        assert event_type in events


def test_persistent_difference_escalates_and_human_rerun(environment):
    settings, db = environment
    reset_bank_mock(force_persistent_difference=True, data_dir=settings.data_dir)
    message = "核对华信科技2025年末银行存款余额，并完成银行函证程序。"
    task_id = _create_task(db, settings.default_engagement_id, message)

    async def scenario():
        runtime, runner = await _runner(settings, db)
        try:
            await runner.run_initial(task_id, settings.default_engagement_id, message)
            await runner.resume(task_id, {"action": "confirm"})
            escalated = _task(db, task_id)
            assert escalated["status"] == "awaiting_human"
            assert escalated["auto_retry_count"] == 2
            assert get_sheet(db, task_id) is None

            review = json.loads(escalated["review_json"])
            assert review["decision"] == "fail"
            assert review["needs_human"] is True
            blocking = db.fetchall(
                "SELECT code, procedure_id, retryable FROM findings WHERE task_id = ? AND severity = 'blocking'",
                (task_id,),
            )
            assert blocking == [{
                "code": "CROSS_FOOT_BANK_DIFFERENCE",
                "procedure_id": "proc_1",
                "retryable": 1,
            }]

            await runner.resume(task_id, {"action": "rerun", "note": "补充对账单后重跑"})
            rerun = _task(db, task_id)
            assert rerun["status"] == "awaiting_human"
            assert rerun["human_rerun_count"] == 1
            assert rerun["auto_retry_count"] == 2

            await runner.resume(task_id, {"action": "resolve", "note": "保留未解决差异并确认待补事项"})
        finally:
            await runtime.close()

    asyncio.run(scenario())

    task = _task(db, task_id)
    assert task["status"] == "awaiting_sheet_confirmation"
    assert task["auto_retry_count"] == 2
    assert task["human_rerun_count"] == 1

    sheet = get_sheet(db, task_id)
    assert sheet["status"] == "needs_human"
    body = {section["key"]: section["body"] for section in sheet["sections"]}
    assert "CROSS_FOOT_BANK_DIFFERENCE" in body["findings"]
    assert "尚未解释" in body["pending"]
    assert "不能形成已完成结论" in body["conclusion"]
    assert "保留未解决差异并确认待补事项" in body["reviewer"]

    with pytest.raises(ValueError):
        export_sheet(db, settings.data_dir, settings.default_engagement_id, sheet)

    confirmed = confirm_sheet(db, sheet)
    result = export_sheet(db, settings.data_dir, settings.default_engagement_id, confirmed)
    assert result["xlsx_path"].endswith(".xlsx")

    events = _events(db, task_id)
    assert "human.rerun" in events
    assert "human.resolved" in events
    assert events.count("human.required") == 2
    assert events.count("retry.triggered") == 4


def test_no_evidence_query_does_not_fabricate_citations(environment):
    settings, db = environment
    message = "最新可持续披露准则对水风险的要求"
    task_id = _create_task(db, settings.default_engagement_id, message)

    async def scenario():
        runtime, runner = await _runner(settings, db)
        try:
            await runner.run_initial(task_id, settings.default_engagement_id, message)
        finally:
            await runtime.close()

    asyncio.run(scenario())

    task = _task(db, task_id)
    assert task["type"] == "simple"
    assert task["citations_json"] == "[]"
    findings = db.fetchall("SELECT code, severity FROM findings WHERE task_id = ?", (task_id,))
    assert findings == [{"code": "NO_STANDARDS_EVIDENCE", "severity": "warning"}]

    sheet = get_sheet(db, task_id)
    assert sheet["no_evidence"] is True
    assert sheet["citations"] == []
    body = {section["key"]: section["body"] for section in sheet["sections"]}
    assert "准则库中未找到依据" in body["conclusion"]
    assert "未生成条款引用" in body["procedures_evidence"]


def test_fresh_seed_bank_state_supports_confirmation(tmp_path):
    settings = Settings(data_dir=tmp_path, llm_mode="fake")
    settings.ensure_dirs()
    db = Database(settings.db_path)
    try:
        seed_all(db, settings)
    finally:
        db.close()

    payload = collect_bank_confirmation(settings.default_engagement_id, 1, data_dir=settings.data_dir)
    assert len(payload["accounts"]) == 3
    assert payload["responses"]["ba_002"]["response"]["status"] == "difference"


def test_export_sheet_to_chosen_directory(environment, tmp_path):
    settings, db = environment
    task_id = _create_task(db, settings.default_engagement_id, "测试导出目录")
    sheet = save_sheet(db, settings.data_dir, settings.default_engagement_id, {
        "task_id": task_id,
        "template_version": "test-v1",
        "status": "awaiting_confirmation",
        "sections": [{"key": "conclusion", "title": "结论", "body": "测试导出目录"}],
        "citations": [],
        "findings": [],
        "review": {},
        "pending": [],
        "no_evidence": True,
    })
    confirmed = confirm_sheet(db, sheet)
    target = tmp_path / "导出文件夹"
    target.mkdir()

    result = export_sheet(db, settings.data_dir, settings.default_engagement_id, confirmed, target_dir=target)
    xlsx_path = Path(result["xlsx_path"])
    json_path = Path(result["json_path"])
    assert xlsx_path.parent == target
    assert json_path.parent == target
    assert xlsx_path.exists() and json_path.exists()

    with pytest.raises(ValueError):
        export_sheet(db, settings.data_dir, settings.default_engagement_id, confirmed, target_dir=tmp_path / "不存在")
