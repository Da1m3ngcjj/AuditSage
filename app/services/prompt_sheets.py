from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from app.db import Database, new_id, utcnow
from app.rag.retriever import citation_exists


SECTION_TITLES = [
    ("engagement_info", "1. 项目信息"),
    ("objective_criteria", "2. 审计目标与依据"),
    ("procedures_evidence", "3. 已执行程序与证据"),
    ("findings", "4. 发现/异常"),
    ("pending", "5. 待补事项"),
    ("conclusion", "6. 结论草稿"),
    ("reviewer", "7. 复核确认"),
]


def _section(key: str, title: str, body: str) -> dict[str, Any]:
    return {"key": key, "title": title, "body": body}


def _engagement_info(engagement: dict[str, Any]) -> str:
    return (
        f"客户：{engagement['client_name']}\n"
        f"审计期间：{engagement['period_start']} 至 {engagement['period_end']}\n"
        f"记账本位币：{engagement['currency']}\n"
        f"项目编号：{engagement['id']}"
    )


def _citation_lines(citations: list[dict[str, Any]]) -> str:
    if not citations:
        return "准则库中未找到可解析依据。"
    return "\n".join(
        f"- {citation['label']} {citation['excerpt'][:180]}{'…' if len(citation['excerpt']) > 180 else ''}"
        for citation in citations
    )


def build_sheet(
    engagement: dict[str, Any],
    task: dict[str, Any],
    intent: dict[str, Any],
    citations: list[dict[str, Any]],
    review: dict[str, Any],
    findings: list[dict[str, Any]] | None = None,
    bank_result: dict[str, Any] | None = None,
    no_evidence: bool = False,
    needs_human: bool = False,
    human_note: str = "",
) -> dict[str, Any]:
    findings = findings or []
    note_suffix = f"\n人工说明：{human_note}" if human_note else ""
    if intent.get("task_type") == "simple":
        objective = "回答审计师提出的准则问题，并形成可追溯的底稿提示单草稿。"
        if no_evidence:
            procedures = "已检索准则库，但未找到与问题直接相关的条款；未生成条款引用或审计结论。"
            conclusion = "准则库中未找到依据，请补充准则资料或调整问题后重试。"
            pending = "补充与问题相关的准则资料；确认后再由审计师判断是否形成结论。"
        else:
            procedures = "已执行准则检索并核对条款原文：\n" + _citation_lines(citations)
            conclusion = "已依据检索到的条款形成提示单草稿；具体审计判断仍需审计师结合项目事实确认。"
            pending = "请审计师确认引用条款、问题理解与结论草稿；如信息不足，补充项目事实。"
        finding_body = "\n".join(
            f"- [{finding['severity']}] {finding['message']}" for finding in findings
        ) or ("准则库未命中，未生成审计结论。" if no_evidence else "本次准则问答未发现执行层面的异常。")
        reviewer = (
            f"审核结论：{review.get('decision', 'pending')}\n"
            f"审核方式：{review.get('reviewer', 'rule_engine')}\n"
            + "\n".join(f"- {finding['message']}" for finding in findings)
            + note_suffix
        )
        sections = [
            _section("engagement_info", SECTION_TITLES[0][1], _engagement_info(engagement)),
            _section("objective_criteria", SECTION_TITLES[1][1], objective + "\n依据：\n" + _citation_lines(citations)),
            _section("procedures_evidence", SECTION_TITLES[2][1], procedures),
            _section("findings", SECTION_TITLES[3][1], finding_body),
            _section("pending", SECTION_TITLES[4][1], pending),
            _section("conclusion", SECTION_TITLES[5][1], conclusion),
            _section("reviewer", SECTION_TITLES[6][1], reviewer),
        ]
    else:
        bank_result = bank_result or {}
        accounts = bank_result.get("accounts", [])
        account_lines = []
        for account in accounts:
            account_lines.append(
                f"- {account['account_id']} {account['bank_name']} {account['account_no']}："
                f"账面 {float(account.get('book_balance', 0)):,.2f}，"
                f"状态 {account.get('confirmation_status', 'unknown')}，"
                f"差额 {account.get('difference') if account.get('difference') is not None else '不适用'}"
            )
        objective = "对全部银行账户、借款和担保实施函证，比对回函与账面记录，并对差异和未回函事项形成底稿记录。"
        procedures = (
            "已通过本地 MCP 读取试算平衡表、银行存款日记账和三家银行对账单，并对全部银行账户发送询证函。\n"
            + "\n".join(account_lines)
            + "\n\n准则依据：\n"
            + _citation_lines(citations)
        )
        finding_lines = []
        for finding in findings:
            finding_lines.append(f"- [{finding['severity']}] {finding.get('code')}：{finding['message']}")
        for account in accounts:
            if account.get("difference") not in (None, 0, 0.0):
                reason = account.get("difference_reason") or "原因尚未解释"
                line = f"- [{account['account_id']}] 回函差额 {float(account['difference']):,.2f}：{reason}"
                evidence = account.get("evidence") or []
                if evidence:
                    line += f"；证据：{'、'.join(str(item) for item in evidence)}"
                if account.get("adjustment"):
                    line += f"；调整建议：{account['adjustment']}"
                finding_lines.append(line)
        if not finding_lines:
            finding_lines.append("未发现未解决的函证差异。")
        pending_lines = []
        for account in accounts:
            if account.get("confirmation_status") == "no_response":
                alternative = "、".join(account.get("alternative_procedures", [])) or "尚未执行替代程序"
                pending_lines.append(
                    f"{account['account_id']}（{account['bank_name']}）未回函；已执行/待执行替代程序：{alternative}；请审计师确认结论。"
                )
            if account.get("difference") not in (None, 0, 0.0) and not account.get("difference_reason"):
                pending_lines.append(
                    f"{account['account_id']} 回函差额 {float(account['difference']):,.2f} 尚未解释；需补充证据或调整账面记录。"
                )
        if not pending_lines:
            pending_lines.append("请审计师确认函证范围、回函差异处理和底稿结论。")
        decision = review.get("decision", "pending")
        conclusion = (
            "函证程序已完成，回函与账面记录已汇总；差异与未回函事项已列入发现或待补事项。"
            if decision == "pass"
            else "存在未解决的函证差异或未完成事项，不能形成已完成结论；请人工处理后重跑或确认待补事项。"
        )
        reviewer = (
            f"审核结论：{decision}\n"
            f"审核方式：{review.get('reviewer', 'rule_engine')}\n"
            f"自动重试次数：{review.get('retry_count', task.get('auto_retry_count', 0))}\n"
            + "\n".join(f"- {finding['message']}" for finding in findings)
            + note_suffix
        )
        sections = [
            _section("engagement_info", SECTION_TITLES[0][1], _engagement_info(engagement)),
            _section("objective_criteria", SECTION_TITLES[1][1], objective + "\n依据：\n" + _citation_lines(citations)),
            _section("procedures_evidence", SECTION_TITLES[2][1], procedures),
            _section("findings", SECTION_TITLES[3][1], "\n".join(finding_lines)),
            _section("pending", SECTION_TITLES[4][1], "\n".join(f"- {item}" for item in pending_lines)),
            _section("conclusion", SECTION_TITLES[5][1], conclusion),
            _section("reviewer", SECTION_TITLES[6][1], reviewer),
        ]

    return {
        "task_id": task["id"],
        "version": 1,
        "template_version": "generic-v1",
        "status": "needs_human" if needs_human else "awaiting_confirmation",
        "no_evidence": no_evidence,
        "sections": sections,
        "citations": citations,
        "findings": findings,
        "review": review,
        "pending": [item for item in (review.get("pending") or [])],
    }


def save_sheet(db: Database, settings_data_dir: Path, engagement_id: str, sheet: dict[str, Any]) -> dict[str, Any]:
    existing = db.fetchone("SELECT MAX(version) AS version FROM prompt_sheets WHERE task_id = ?", (sheet["task_id"],))
    version = (existing["version"] or 0) + 1 if existing else 1
    old = db.fetchall("SELECT id FROM prompt_sheets WHERE task_id = ? AND status != 'superseded'", (sheet["task_id"],))
    for row in old:
        db.update("prompt_sheets", row["id"], {"status": "superseded", "updated_at": utcnow()})
    sheet_id = new_id("sheet")
    sheet["id"] = sheet_id
    sheet["version"] = version
    output_dir = settings_data_dir / "engagements" / engagement_id / "outputs"
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / f"{sheet_id}.json"
    json_path.write_text(json.dumps(sheet, ensure_ascii=False, indent=2), encoding="utf-8")
    db.insert("prompt_sheets", {
        "id": sheet_id,
        "task_id": sheet["task_id"],
        "version": version,
        "template_version": sheet["template_version"],
        "status": sheet["status"],
        "json_path": str(json_path),
        "xlsx_path": None,
        "confirmed_by": None,
        "confirmed_at": None,
        "created_at": utcnow(),
        "updated_at": utcnow(),
    })
    for index, section in enumerate(sheet["sections"]):
        db.insert("prompt_sheet_sections", {
            "id": new_id("sec"),
            "sheet_id": sheet_id,
            "section_key": section["key"],
            "title": section["title"],
            "content_json": {"body": section["body"]},
            "order": index,
        })
    return get_sheet(db, sheet["task_id"])


def _content_body(value: Any) -> str:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return value
    if isinstance(value, dict):
        return str(value.get("body", ""))
    return ""


def get_sheet(db: Database, task_id: str) -> dict[str, Any] | None:
    row = db.fetchone(
        "SELECT * FROM prompt_sheets WHERE task_id = ? AND status != 'superseded' ORDER BY version DESC LIMIT 1",
        (task_id,),
    )
    if row is None:
        return None
    sections = db.fetchall(
        'SELECT section_key, title, content_json, "order" FROM prompt_sheet_sections WHERE sheet_id = ? ORDER BY "order"',
        (row["id"],),
    )
    sheet = {
        "id": row["id"],
        "task_id": row["task_id"],
        "version": row["version"],
        "template_version": row["template_version"],
        "status": row["status"],
        "json_path": row["json_path"],
        "xlsx_path": row["xlsx_path"],
        "confirmed_by": row["confirmed_by"],
        "confirmed_at": row["confirmed_at"],
        "created_at": row["created_at"],
        "sections": [
            {
                "key": section["section_key"],
                "title": section["title"],
                "body": _content_body(section["content_json"]),
            }
            for section in sections
        ],
    }
    if row["json_path"] and Path(row["json_path"]).exists():
        stored = json.loads(Path(row["json_path"]).read_text(encoding="utf-8"))
        sheet.update({key: stored.get(key) for key in ("citations", "findings", "review", "no_evidence", "pending")})
    return sheet


def update_sheet_content(db: Database, sheet: dict[str, Any], sections: list[dict[str, Any]]) -> dict[str, Any]:
    for item in sections:
        existing = db.fetchone(
            "SELECT id FROM prompt_sheet_sections WHERE sheet_id = ? AND section_key = ?",
            (sheet["id"], item["key"]),
        )
        if existing:
            db.update("prompt_sheet_sections", existing["id"], {"content_json": {"body": item["body"]}})
    db.update("prompt_sheets", sheet["id"], {"status": "awaiting_confirmation", "updated_at": utcnow()})
    return get_sheet(db, sheet["task_id"]) or sheet


def confirm_sheet(db: Database, sheet: dict[str, Any], actor: str = "auditor") -> dict[str, Any]:
    for citation in sheet.get("citations", []):
        if not citation_exists(db, citation["chunk_id"]):
            raise ValueError(f"引用无法解析：{citation.get('label') or citation.get('chunk_id')}")
    task = db.fetchone("SELECT engagement_id FROM audit_tasks WHERE id = ?", (sheet["task_id"],))
    db.update("prompt_sheets", sheet["id"], {
        "status": "confirmed",
        "confirmed_by": actor,
        "confirmed_at": utcnow(),
        "updated_at": utcnow(),
    })
    db.append_event(
        engagement_id=task["engagement_id"] if task else None,
        task_id=sheet["task_id"],
        actor="human",
        event_type="sheet.confirmed",
        payload={"sheet_id": sheet["id"], "version": sheet["version"]},
    )
    return get_sheet(db, sheet["task_id"]) or sheet


def reject_sheet(db: Database, sheet: dict[str, Any], comments: str) -> None:
    task = db.fetchone("SELECT engagement_id FROM audit_tasks WHERE id = ?", (sheet["task_id"],))
    db.update("prompt_sheets", sheet["id"], {"status": "superseded", "updated_at": utcnow()})
    db.append_event(
        engagement_id=task["engagement_id"] if task else None,
        task_id=sheet["task_id"],
        actor="human",
        event_type="sheet.rejected",
        payload={"sheet_id": sheet["id"], "comments": comments},
    )


def export_sheet(
    db: Database,
    settings_data_dir: Path,
    engagement_id: str,
    sheet: dict[str, Any],
    target_dir: Path | None = None,
) -> dict[str, Any]:
    if sheet["status"] not in {"confirmed", "exported"}:
        raise ValueError("提示单未经人工确认，不能导出")
    if target_dir is None:
        output_dir = settings_data_dir / "engagements" / engagement_id / "outputs"
    else:
        output_dir = target_dir
        if not output_dir.is_absolute():
            raise ValueError("导出文件夹必须是绝对路径")
        if not output_dir.exists():
            raise ValueError("导出文件夹不存在")
        if not output_dir.is_dir():
            raise ValueError("导出路径不是文件夹")
    output_dir.mkdir(parents=True, exist_ok=True)
    xlsx_path = output_dir / f"audit_workpaper_{sheet['task_id']}_{sheet['version']}.xlsx"
    workbook = Workbook()
    ws = workbook.active
    ws.title = "审计工作底稿提示单"
    title_font = Font(bold=True, size=14)
    label_fill = PatternFill("solid", fgColor="E8EEF7")
    ws["A1"] = "审计工作底稿提示单"
    ws["A1"].font = title_font
    ws.merge_cells("A1:B1")
    ws["A2"] = "模板版本"
    ws["B2"] = sheet["template_version"]
    ws["A3"] = "提示单状态"
    ws["B3"] = sheet["status"]
    row = 5
    for section in sheet["sections"]:
        ws.cell(row=row, column=1, value=section["title"]).font = Font(bold=True)
        ws.cell(row=row, column=1).fill = label_fill
        ws.cell(row=row, column=2, value=section["body"]).alignment = Alignment(wrap_text=True, vertical="top")
        ws.row_dimensions[row].height = 72
        row += 1
    citation_ws = workbook.create_sheet("准则引用")
    citation_ws.append(["引用", "准则", "版本", "条款", "原文摘录", "来源"])
    for citation in sheet.get("citations", []):
        citation_ws.append([
            citation.get("label"),
            citation.get("title"),
            citation.get("version"),
            citation.get("article"),
            citation.get("excerpt"),
            citation.get("source_url"),
        ])
    find_ws = workbook.create_sheet("发现与待补")
    find_ws.append(["类型", "级别", "编号", "说明"])
    for finding in sheet.get("findings", []):
        find_ws.append([finding.get("source"), finding.get("severity"), finding.get("code"), finding.get("message")])
    for pending in sheet.get("pending", []):
        find_ws.append(["pending", "info", "PENDING", pending])
    workbook.save(xlsx_path)
    json_path = output_dir / f"audit_workpaper_{sheet['task_id']}_{sheet['version']}.json"
    json_path.write_text(json.dumps(sheet, ensure_ascii=False, indent=2), encoding="utf-8")
    db.update("prompt_sheets", sheet["id"], {"status": "exported", "xlsx_path": str(xlsx_path), "updated_at": utcnow()})
    db.append_event(
        engagement_id=engagement_id,
        task_id=sheet["task_id"],
        actor="human",
        event_type="sheet.exported",
        payload={"sheet_id": sheet["id"], "xlsx_path": str(xlsx_path), "json_path": str(json_path)},
    )
    return {"xlsx_path": str(xlsx_path), "json_path": str(json_path), "sheet": get_sheet(db, sheet["task_id"])}
