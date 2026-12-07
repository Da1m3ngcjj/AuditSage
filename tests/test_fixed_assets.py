from __future__ import annotations

import asyncio
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from app.agents.graph import GraphRuntime
from app.config import Settings
from app.db import Database, new_id, utcnow
from app.services import datasets
from app.services.task_runner import TaskRunner
from app.specialists.base import SpecialistContext
from app.specialists.fixed_assets import FixedAssetSpecialist


SECTION_KEYS = [
    "procedure_info",
    "objective_basis",
    "population_completeness",
    "sampling",
    "test_results",
    "exceptions",
    "evidence",
    "conclusion",
    "signoff",
]


def _context(settings: Settings, db: Database, attempt: int = 0) -> SpecialistContext:
    engagement = db.fetchone(
        "SELECT * FROM audit_engagements WHERE id = ?",
        (settings.default_engagement_id,),
    )
    return SpecialistContext(
        db=db,
        settings=settings,
        task={"id": "task_fa", "engagement_id": settings.default_engagement_id, "message": "执行固定资产折旧摊销测算"},
        engagement=engagement,
        procedure={
            "id": "proc_fa",
            "specialist": "fixed_assets",
            "objective": "对固定资产与无形资产执行折旧摊销测算，并与试算平衡表勾稽",
        },
        attempt=attempt,
    )


def _run(settings: Settings, db: Database, attempt: int = 0):
    specialist = FixedAssetSpecialist()
    ctx = _context(settings, db, attempt)
    result = asyncio.run(specialist.execute(ctx))
    findings = []
    seen = set()
    for item in [*result.findings, *specialist.review(ctx, result)]:
        key = (item["code"], item["message"], item.get("evidence_ref"))
        if key in seen:
            continue
        seen.add(key)
        findings.append(dict(item))
    return result, findings


def _codes(findings: list[dict[str, Any]]) -> set[str]:
    return {item["code"] for item in findings}


def _blocking(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [item for item in findings if item["severity"] == "blocking"]


def _documents(settings: Settings) -> Path:
    return settings.engagement_dir / "documents"


def _register_path(settings: Settings) -> Path:
    path = datasets.find_dataset_file(_documents(settings), "fixed_asset_register")
    assert path is not None
    return path


def _policy_path(settings: Settings) -> Path:
    path = datasets.find_dataset_file(_documents(settings), "fixed_asset_policy")
    assert path is not None
    return path


def _set_cell(path: Path, first_value: str, header: str, value: Any) -> None:
    workbook = load_workbook(path)
    sheet = workbook.worksheets[0]
    headers = [str(cell.value).strip() if cell.value is not None else "" for cell in sheet[1]]
    column = headers.index(header) + 1
    for row in sheet.iter_rows(min_row=2):
        if str(row[0].value) == first_value:
            sheet.cell(row=row[0].row, column=column, value=value)
    workbook.save(path)


def _trial_balance_path(settings: Settings) -> Path:
    path = next(_documents(settings).glob("02_试算平衡表*.xlsx"))
    return path


def _correct_fa002(settings: Settings) -> None:
    _set_cell(_register_path(settings), "FA-002", "本期账面折旧", 760000.00)
    _set_cell(_trial_balance_path(settings), "1602", "期末余额", 13608750.00)


def _assets(result) -> dict[str, dict[str, Any]]:
    return {item["asset_id"]: item for item in result.result_json["assets"]}


def test_seed_engagement_has_materiality(environment):
    settings, db = environment
    engagement = db.fetchone(
        "SELECT overall_materiality, performance_materiality, trivial_threshold, materiality_basis "
        "FROM audit_engagements WHERE id = ?",
        (settings.default_engagement_id,),
    )
    assert engagement["overall_materiality"] == 430000.0
    assert engagement["performance_materiality"] == 322500.0
    assert engagement["trivial_threshold"] == 10000.0
    assert "0.5%" in engagement["materiality_basis"]


def test_existing_engagement_backfills_missing_materiality(environment):
    settings, db = environment
    db.execute(
        "UPDATE audit_engagements SET overall_materiality = NULL, performance_materiality = NULL, "
        "trivial_threshold = NULL, materiality_basis = NULL WHERE id = ?",
        (settings.default_engagement_id,),
    )

    from app.services.bootstrap import seed_all

    seed_all(db, settings)

    engagement = db.fetchone(
        "SELECT overall_materiality, performance_materiality, trivial_threshold FROM audit_engagements WHERE id = ?",
        (settings.default_engagement_id,),
    )
    assert engagement == {
        "overall_materiality": 430000.0,
        "performance_materiality": 322500.0,
        "trivial_threshold": 10000.0,
    }


def test_rules_route_fixed_assets_message_to_specialist_plan():
    from app.llm import classify_rules, plan_rules

    message = "执行固定资产盘点与折旧摊销审计程序并形成底稿。"
    intent = {**classify_rules(message), "message": message}
    assert intent["task_type"] == "complex"
    plan = plan_rules(intent)
    assert [item["specialist"] for item in plan["procedures"]] == ["fixed_assets"]
    assert plan["procedures"][0]["id"] == "proc_1"
    assert "fixed_asset_register" in plan["procedures"][0]["inputs"]


def test_rules_route_chinese_procedure_names_to_fixed_assets():
    from app.llm import plan_rules

    plan = plan_rules({"message": "执行固定资产审计", "procedures": [{"name": "固定资产折旧与摊销"}]})
    assert [item["specialist"] for item in plan["procedures"]] == ["fixed_assets"]


def test_corrected_register_passes_with_tables_and_summary(environment):
    settings, db = environment
    _set_cell(_policy_path(settings), "通用设备", "使用月数", 120)
    _correct_fa002(settings)

    result, findings = _run(settings, db)

    assert result.status == "succeeded"
    assert _blocking(findings) == []
    assert "FA_RECALC_DIFF" not in _codes(findings)
    assert "FA_POLICY_MISMATCH" not in _codes(findings)
    assert {"FA_ADDITION_NO_SUPPORT", "FA_DISPOSAL_NO_SUPPORT", "FA_FULLY_DEPRECIATED"} <= _codes(findings)

    assets = _assets(result)
    assert assets["FA-002"]["diff"] == Decimal("0.00")
    assert assets["FA-002"]["status"] == "相符"
    assert assets["FA-003"]["status"] == "相符"
    assert assets["FA-004"]["status"] == "已提足"
    assert assets["FA-005"]["status"] == "已处置"

    assert [section["section_key"] for section in result.workpaper_sections] == SECTION_KEYS
    assert len(result.workpaper_sections) == 9
    test_results = result.workpaper_sections[4]["body"]
    assert "逐项测试" in test_results
    assert "类别汇总" in test_results
    assert "FA-001" in test_results
    assert "12,000,000.00" in test_results

    plan = result.result_json["sample_plan"]
    assert plan["population_size"] == 7
    assert plan["sample_size"] == 5
    assert len(result.samples) == plan["sample_size"]
    assert all(item["item_type"] == "asset" for item in result.samples)
    exception_refs = {item["item_ref"] for item in result.samples if item["selected_reason"] == "例外全选"}
    assert exception_refs == {"FA-004", "FA-005", "FA-006"}


def test_under_depreciation_blocks_then_correction_passes(environment):
    settings, db = environment
    _set_cell(_policy_path(settings), "通用设备", "使用月数", 120)

    result, findings = _run(settings, db)

    recalc = [item for item in findings if item["code"] == "FA_RECALC_DIFF"]
    assert len(recalc) == 1
    assert recalc[0]["amount"] == Decimal("12000.00")
    assert recalc[0]["severity"] == "blocking"
    assert recalc[0]["retryable"] is False
    assets = _assets(result)
    assert assets["FA-002"]["diff"] == Decimal("-12000.00")
    assert assets["FA-002"]["status"] == "少提"
    assert "FA-002" in result.workpaper_sections[5]["body"]

    _correct_fa002(settings)

    fixed, fixed_findings = _run(settings, db)
    assert fixed.status == "succeeded"
    assert _blocking(fixed_findings) == []
    assert _assets(fixed)["FA-002"]["diff"] == Decimal("0.00")


def test_policy_life_mismatch_blocks_and_correction_passes(environment):
    settings, db = environment

    result, findings = _run(settings, db)

    mismatch = [item for item in findings if item["code"] == "FA_POLICY_MISMATCH"]
    assert len(mismatch) == 1
    assert "FA-003" in mismatch[0]["message"]
    assert "120" in mismatch[0]["message"] and "144" in mismatch[0]["message"]
    assert mismatch[0]["severity"] == "blocking"
    assert _assets(result)["FA-003"]["status"] == "政策不符"

    _set_cell(_policy_path(settings), "通用设备", "使用月数", 120)
    _correct_fa002(settings)

    fixed, fixed_findings = _run(settings, db)
    assert _blocking(fixed_findings) == []
    assert "FA_POLICY_MISMATCH" not in _codes(fixed_findings)


def test_trial_balance_tie_failure_blocks(environment):
    settings, db = environment
    _set_cell(_trial_balance_path(settings), "1602", "期末余额", 13000000.00)

    result, findings = _run(settings, db)

    tie = [item for item in findings if item["code"] == "FA_TB_TIE"]
    assert len(tie) == 1
    assert "1602" in tie[0]["message"]
    assert tie[0]["amount"] == Decimal("596750.00")
    assert result.status == "succeeded"


def test_duplicate_asset_id_is_reported(environment):
    settings, db = environment
    path = _register_path(settings)
    workbook = load_workbook(path)
    sheet = workbook.worksheets[0]
    duplicate = [cell.value for cell in sheet[2]]
    sheet.append(duplicate)
    workbook.save(path)

    result, findings = _run(settings, db)

    assert result.status == "failed"
    duplicate_findings = [item for item in findings if item["code"] == "FA_DUPLICATE_ASSET_ID"]
    assert len(duplicate_findings) == 1
    assert duplicate_findings[0]["severity"] == "blocking"
    assert duplicate_findings[0]["retryable"] is False


def test_missing_dataset_returns_retryable_tool_error(tmp_path):
    settings = Settings(data_dir=tmp_path / "empty", llm_mode="fake")
    settings.ensure_dirs()
    engagement = {
        "id": settings.default_engagement_id,
        "period_start": "2025-01-01",
        "period_end": "2025-12-31",
        "overall_materiality": 430000.0,
        "performance_materiality": 322500.0,
        "trivial_threshold": 10000.0,
        "materiality_basis": "测试",
    }
    specialist = FixedAssetSpecialist()
    ctx = SpecialistContext(
        db=None,
        settings=settings,
        task={"id": "task_fa_missing", "message": "固定资产折旧测算"},
        engagement=engagement,
        procedure={"id": "proc_fa", "specialist": "fixed_assets", "objective": "折旧测算"},
        attempt=0,
    )

    result = asyncio.run(specialist.execute(ctx))
    findings = specialist.review(ctx, result)

    assert result.status == "failed"
    tool = [item for item in findings if item["code"] == "FA_TOOL_ERROR"]
    assert len(tool) == 1
    assert tool[0]["severity"] == "blocking"
    assert tool[0]["retryable"] is True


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


def test_graph_runs_fixed_assets_and_passes_after_human_rerun(environment, monkeypatch):
    settings, db = environment
    _set_cell(_policy_path(settings), "通用设备", "使用月数", 120)
    plan = {
        "plan_version": 1,
        "procedures": [{
            "id": "proc_fa",
            "specialist": "fixed_assets",
            "objective": "对固定资产与无形资产执行折旧摊销测算，并与试算平衡表勾稽",
        }],
        "human_confirmation_required": True,
    }
    monkeypatch.setattr("app.agents.nodes.plan_rules", lambda intent: plan)
    message = "执行固定资产盘点与折旧摊销审计程序并形成底稿。"
    task_id = _create_task(db, settings.default_engagement_id, message)

    async def run_once() -> None:
        runtime = GraphRuntime(db, settings)
        await runtime.start()
        runner = TaskRunner(runtime, db)
        try:
            await runner.run_initial(task_id, settings.default_engagement_id, message)
            if _task(db, task_id)["status"] == "awaiting_plan_confirmation":
                await runner.resume(task_id, {"action": "confirm"})
        finally:
            await runtime.close()

    asyncio.run(run_once())

    task = _task(db, task_id)
    assert task["status"] == "awaiting_human"
    findings = db.fetchall("SELECT code, amount, retryable FROM findings WHERE task_id = ?", (task_id,))
    recalc = [item for item in findings if item["code"] == "FA_RECALC_DIFF"]
    assert len(recalc) == 1
    assert recalc[0]["amount"] == 12000.0
    assert recalc[0]["retryable"] == 0
    procedure = db.fetchone("SELECT status FROM audit_procedures WHERE id = 'proc_fa'")
    assert procedure["status"] == "awaiting_human"

    _correct_fa002(settings)

    async def rerun() -> None:
        runtime = GraphRuntime(db, settings)
        await runtime.start()
        runner = TaskRunner(runtime, db)
        try:
            await runner.resume(task_id, {"action": "rerun"})
        finally:
            await runtime.close()

    asyncio.run(rerun())

    task = _task(db, task_id)
    assert task["status"] == "awaiting_sheet_confirmation"
    assert json.loads(task["review_json"])["decision"] == "pass"
    findings = db.fetchall("SELECT code FROM findings WHERE task_id = ?", (task_id,))
    assert "FA_RECALC_DIFF" not in {item["code"] for item in findings}

    latest = db.fetchone(
        "SELECT result_json FROM procedure_results WHERE procedure_id = 'proc_fa' ORDER BY rowid DESC LIMIT 1"
    )
    payload = json.loads(latest["result_json"])
    assert len(payload["workpaper_sections"]) == 9
    assert payload["result_json"]["sample_plan"]["population_size"] == 7
    assert payload["result_json"]["tb_checks"]
    assert all(item["ok"] for item in payload["result_json"]["tb_checks"])
