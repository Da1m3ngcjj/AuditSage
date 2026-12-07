from __future__ import annotations

import asyncio
import json
import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.agents.graph import GraphRuntime
from app.config import settings
from app.db import Database, new_id, utcnow
from app.llm import get_llm
from app.mcp_client import reset_bank_mock_async, reset_confirmations_async
from app.rag.retriever import retrieve
from app.services.bootstrap import seed_all
from app.services.documents import add_document, infer_format, parse_file
from app.services.prompt_sheets import (
    confirm_sheet,
    export_sheet,
    get_sheet,
    reject_sheet,
    update_sheet_content,
)
from app.services.task_runner import TaskRunner


logger = logging.getLogger(__name__)


def _json_loads(value: Any, default: Any) -> Any:
    if not value:
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


def _task_payload(db: Database, task: dict[str, Any]) -> dict[str, Any]:
    findings = db.fetchall(
        "SELECT id, source, code, severity, message, evidence_ref, status, created_at "
        "FROM findings WHERE task_id = ? ORDER BY created_at ASC",
        (task["id"],),
    )
    review_row = db.fetchone(
        "SELECT * FROM review_decisions WHERE task_id = ? ORDER BY created_at DESC LIMIT 1",
        (task["id"],),
    )
    runs = db.fetchall(
        "SELECT id, node, actor, model, status, input_ref, output_ref, error_json, "
        "started_at, ended_at, duration_ms FROM agent_runs WHERE task_id = ? ORDER BY started_at ASC",
        (task["id"],),
    )
    for run in runs:
        run["error"] = _json_loads(run.pop("error_json", None), None)
    sheet = get_sheet(db, task["id"])
    plan = _json_loads(task.get("plan_json"), {})
    subagent = _json_loads(task.get("subagent_json"), {})
    return {
        "id": task["id"],
        "engagement_id": task["engagement_id"],
        "message": task["message"],
        "type": task["type"],
        "status": task["status"],
        "intent": _json_loads(task.get("intent_json"), {}),
        "plan": plan,
        "citations": _json_loads(task.get("citations_json"), []),
        "subagent_summary": subagent.get("summary"),
        "auto_retry_count": task["auto_retry_count"],
        "human_rerun_count": task["human_rerun_count"],
        "error": task.get("error"),
        "created_at": task["created_at"],
        "updated_at": task["updated_at"],
        "completed_at": task.get("completed_at"),
        "findings": findings,
        "review": _json_loads(review_row["payload_json"], {}) if review_row else {},
        "runs": runs,
        "sheet": sheet,
    }


def _get_task(db: Database, task_id: str) -> dict[str, Any]:
    task = db.fetchone("SELECT * FROM audit_tasks WHERE id = ?", (task_id,))
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return task


def _get_sheet_row(db: Database, sheet_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    row = db.fetchone("SELECT * FROM prompt_sheets WHERE id = ?", (sheet_id,))
    if row is None:
        raise HTTPException(status_code=404, detail="提示单不存在")
    task = _get_task(db, row["task_id"])
    return row, task


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.ensure_dirs()
    db = Database(settings.db_path)
    seed_all(db, settings)
    runtime = GraphRuntime(db, settings)
    await runtime.start()
    runner = TaskRunner(runtime, db)
    app.state.db = db
    app.state.runtime = runtime
    app.state.runner = runner
    try:
        yield
    finally:
        await runtime.close()
        db.close()


app = FastAPI(title="AuditSage", version="0.1.0", lifespan=lifespan)


def _db(request: Request) -> Database:
    return request.app.state.db


def _runner(request: Request) -> TaskRunner:
    return request.app.state.runner


class TaskCreate(BaseModel):
    engagement_id: str = Field(default=settings.default_engagement_id)
    message: str = Field(min_length=2, max_length=2000)


class PlanDecision(BaseModel):
    action: Literal["confirm", "edit", "cancel"]
    plan: dict[str, Any] | None = None


class HumanDecision(BaseModel):
    action: Literal["resolve", "rerun", "cancel"]
    note: str = ""


class ExportRequest(BaseModel):
    target_dir: str | None = None


class DirectoryDialogRequest(BaseModel):
    initial_dir: str | None = None


_dialog_lock = threading.Lock()


class SectionUpdate(BaseModel):
    key: str
    body: str


class SheetUpdate(BaseModel):
    sections: list[SectionUpdate]


@app.get("/api/health")
async def health(request: Request):
    db = _db(request)
    llm = get_llm(settings)
    model_health = await asyncio.to_thread(llm.health)
    docs = db.fetchone("SELECT COUNT(*) AS n FROM engagement_documents", ())
    return {
        "ok": True,
        "app": settings.app_name,
        "env": settings.env,
        "local_only": True,
        "llm_mode": settings.llm_mode,
        "model_health": model_health,
        "checkpointer": request.app.state.runtime.checkpointer_name,
        "documents": docs["n"] if docs else 0,
    }


@app.get("/api/engagement")
def current_engagement(request: Request):
    db = _db(request)
    engagement = db.fetchone("SELECT * FROM audit_engagements WHERE id = ?", (settings.default_engagement_id,))
    if engagement is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    documents = db.fetchall(
        "SELECT id, filename, format, category, parse_status, error, created_at "
        "FROM engagement_documents WHERE engagement_id = ? ORDER BY filename",
        (engagement["id"],),
    )
    return {"engagement": engagement, "documents": documents}


@app.get("/api/engagements/{engagement_id}")
def get_engagement(engagement_id: str, request: Request):
    db = _db(request)
    engagement = db.fetchone("SELECT * FROM audit_engagements WHERE id = ?", (engagement_id,))
    if engagement is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    documents = db.fetchall(
        "SELECT id, filename, format, category, parse_status, error, created_at "
        "FROM engagement_documents WHERE engagement_id = ? ORDER BY filename",
        (engagement_id,),
    )
    return {"engagement": engagement, "documents": documents}


@app.post("/api/engagements/{engagement_id}/documents")
async def upload_document(
    engagement_id: str,
    request: Request,
    file: UploadFile = File(...),
    category: str | None = Form(default=None),
):
    db = _db(request)
    db_engagement = db.fetchone("SELECT id FROM audit_engagements WHERE id = ?", (engagement_id,))
    if db_engagement is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    filename = file.filename or "upload"
    try:
        infer_format(filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    tmp_dir = settings.data_dir / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = tmp_dir / f"{new_id('upload')}_{Path(filename).name}"
    tmp_path.write_bytes(await file.read())
    engagement_dir = settings.data_dir / "engagements" / engagement_id
    try:
        document = add_document(
            db=db,
            settings_data_dir=settings.data_dir,
            engagement_dir=engagement_dir,
            engagement_id=engagement_id,
            source_path=tmp_path,
            filename=filename,
            category=category,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        if tmp_path.exists():
            tmp_path.unlink()
    db.append_event(
        engagement_id=engagement_id,
        task_id=None,
        actor="human",
        event_type="document.uploaded",
        payload={"document_id": document["id"], "filename": document["filename"]},
    )
    return document


@app.delete("/api/documents/{document_id}")
def remove_document(document_id: str, request: Request):
    db = _db(request)
    document = db.fetchone("SELECT * FROM engagement_documents WHERE id = ?", (document_id,))
    if document is None:
        raise HTTPException(status_code=404, detail="文件不存在")
    db.execute("DELETE FROM engagement_documents WHERE id = ?", (document_id,))
    db.append_event(
        engagement_id=document["engagement_id"],
        task_id=None,
        actor="human",
        event_type="document.removed",
        payload={"document_id": document_id, "filename": document["filename"]},
    )
    return {"ok": True}


@app.delete("/api/engagements/{engagement_id}/documents")
def remove_all_documents(engagement_id: str, request: Request):
    db = _db(request)
    engagement = db.fetchone("SELECT id FROM audit_engagements WHERE id = ?", (engagement_id,))
    if engagement is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    documents = db.fetchall(
        "SELECT id, filename FROM engagement_documents WHERE engagement_id = ?",
        (engagement_id,),
    )
    db.execute("DELETE FROM engagement_documents WHERE engagement_id = ?", (engagement_id,))
    db.append_event(
        engagement_id=engagement_id,
        task_id=None,
        actor="human",
        event_type="documents.cleared",
        payload={"count": len(documents), "filenames": [row["filename"] for row in documents]},
    )
    return {"ok": True, "removed": len(documents)}


@app.post("/api/documents/{document_id}/reparse")
def reparse_document(document_id: str, request: Request):
    db = _db(request)
    document = db.fetchone("SELECT * FROM engagement_documents WHERE id = ?", (document_id,))
    if document is None:
        raise HTTPException(status_code=404, detail="文件不存在")
    path = Path(document["storage_path"])
    if not path.exists():
        db.update("engagement_documents", document_id, {"parse_status": "failed", "error": "原始文件不存在"})
        raise HTTPException(status_code=400, detail="原始文件不存在")
    parsed_path = settings.data_dir / "engagements" / document["engagement_id"] / "parsed" / f"{document_id}.json"
    try:
        parsed = parse_file(path)
        parsed_path.write_text(json.dumps(parsed, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as exc:
        db.update("engagement_documents", document_id, {"parse_status": "failed", "error": str(exc)})
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.update("engagement_documents", document_id, {
        "parse_status": "parsed",
        "parsed_artifact_path": str(parsed_path),
        "error": None,
    })
    return {"ok": True, "document_id": document_id}


@app.get("/api/tasks/recent")
def recent_tasks(request: Request):
    db = _db(request)
    rows = db.fetchall(
        "SELECT * FROM audit_tasks ORDER BY created_at DESC LIMIT 20",
    )
    return {"tasks": [_task_payload(db, row) for row in rows]}


@app.post("/api/tasks")
async def create_task(body: TaskCreate, request: Request):
    db = _db(request)
    engagement = db.fetchone("SELECT * FROM audit_engagements WHERE id = ?", (body.engagement_id,))
    if engagement is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    documents = db.fetchone(
        "SELECT COUNT(*) AS n FROM engagement_documents WHERE engagement_id = ?",
        (body.engagement_id,),
    )
    if not documents or not documents["n"]:
        raise HTTPException(status_code=400, detail="请先上传至少一份资料")
    task_id = new_id("task")
    now = utcnow()
    db.insert("audit_tasks", {
        "id": task_id,
        "engagement_id": body.engagement_id,
        "type": "unknown",
        "message": body.message.strip(),
        "intent_json": None,
        "status": "received",
        "auto_retry_count": 0,
        "human_rerun_count": 0,
        "review_json": None,
        "plan_json": None,
        "citations_json": None,
        "subagent_json": None,
        "error": None,
        "created_at": now,
        "updated_at": now,
        "completed_at": None,
    })
    db.append_event(
        engagement_id=body.engagement_id,
        task_id=task_id,
        actor="human",
        event_type="task.created",
        payload={"message": body.message.strip()},
    )
    _runner(request).spawn_initial(task_id, body.engagement_id, body.message.strip())
    await asyncio.sleep(0)
    return _task_payload(db, _get_task(db, task_id))


@app.get("/api/tasks/{task_id}")
def get_task(task_id: str, request: Request):
    db = _db(request)
    return _task_payload(db, _get_task(db, task_id))


@app.get("/api/tasks/{task_id}/events")
async def task_events(task_id: str, request: Request, after: int = 0):
    db = _db(request)
    _get_task(db, task_id)

    async def stream():
        last = max(after, 0)
        while True:
            if await request.is_disconnected():
                break
            rows = db.list_events(task_id, after_rowid=last)
            for row in rows:
                last = row["seq"]
                payload = json.dumps(row, ensure_ascii=False)
                yield f"id: {row['seq']}\nevent: {row['event_type']}\ndata: {payload}\n\n"
            if not rows:
                yield ": keep-alive\n\n"
            await asyncio.sleep(1.0)

    return StreamingResponse(stream(), media_type="text/event-stream", headers={
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no",
    })


@app.post("/api/tasks/{task_id}/plan")
async def decide_plan(task_id: str, body: PlanDecision, request: Request):
    db = _db(request)
    task = _get_task(db, task_id)
    if task["status"] != "awaiting_plan_confirmation":
        raise HTTPException(status_code=409, detail="任务当前不在等待计划确认")
    value: dict[str, Any] = {"action": body.action}
    if body.action == "edit":
        if not body.plan:
            raise HTTPException(status_code=400, detail="编辑计划时必须提交 plan")
        value["plan"] = body.plan
    _runner(request).spawn_resume(task_id, value)
    await asyncio.sleep(0)
    return _task_payload(db, _get_task(db, task_id))


@app.post("/api/tasks/{task_id}/human")
async def decide_human(task_id: str, body: HumanDecision, request: Request):
    db = _db(request)
    task = _get_task(db, task_id)
    if task["status"] != "awaiting_human":
        raise HTTPException(status_code=409, detail="任务当前不在等待人工处理")
    _runner(request).spawn_resume(task_id, {"action": body.action, "note": body.note})
    await asyncio.sleep(0)
    return _task_payload(db, _get_task(db, task_id))


@app.get("/api/tasks/{task_id}/sheet")
def task_sheet(task_id: str, request: Request):
    db = _db(request)
    _get_task(db, task_id)
    sheet = get_sheet(db, task_id)
    if sheet is None:
        raise HTTPException(status_code=404, detail="提示单尚未生成")
    return sheet


@app.put("/api/sheets/{sheet_id}")
def edit_sheet(sheet_id: str, body: SheetUpdate, request: Request):
    db = _db(request)
    _, task = _get_sheet_row(db, sheet_id)
    sheet = get_sheet(db, task["id"])
    if sheet is None or sheet["id"] != sheet_id:
        raise HTTPException(status_code=404, detail="提示单不存在")
    if sheet["status"] not in {"awaiting_confirmation", "needs_human"}:
        raise HTTPException(status_code=409, detail="当前状态不能编辑")
    updated = update_sheet_content(db, sheet, [item.model_dump() for item in body.sections])
    db.append_event(
        engagement_id=task["engagement_id"],
        task_id=task["id"],
        actor="human",
        event_type="sheet.edited",
        payload={"sheet_id": sheet_id, "sections": [item.key for item in body.sections]},
    )
    return updated


@app.post("/api/sheets/{sheet_id}/confirm")
def confirm_sheet_endpoint(sheet_id: str, request: Request):
    db = _db(request)
    _, task = _get_sheet_row(db, sheet_id)
    sheet = get_sheet(db, task["id"])
    if sheet is None or sheet["id"] != sheet_id:
        raise HTTPException(status_code=404, detail="提示单不存在")
    try:
        confirmed = confirm_sheet(db, sheet)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.update("audit_tasks", task["id"], {"status": "confirmed", "updated_at": utcnow()})
    db.append_event(
        engagement_id=task["engagement_id"],
        task_id=task["id"],
        actor="human",
        event_type="task.confirmed",
        payload={"sheet_id": sheet_id},
    )
    return confirmed


@app.post("/api/sheets/{sheet_id}/reject")
async def reject_sheet_endpoint(sheet_id: str, request: Request, comments: str = Form(default="")):
    db = _db(request)
    _, task = _get_sheet_row(db, sheet_id)
    sheet = get_sheet(db, task["id"])
    if sheet is None or sheet["id"] != sheet_id:
        raise HTTPException(status_code=404, detail="提示单不存在")
    reject_sheet(db, sheet, comments)
    human_rerun_count = int(task.get("human_rerun_count") or 0) + 1
    db.update("audit_tasks", task["id"], {
        "status": "running",
        "human_rerun_count": human_rerun_count,
        "auto_retry_count": 0,
        "updated_at": utcnow(),
    })
    db.append_event(
        engagement_id=task["engagement_id"],
        task_id=task["id"],
        actor="human",
        event_type="task.rerun_requested",
        payload={"sheet_id": sheet_id, "comments": comments, "human_rerun_count": human_rerun_count},
    )
    _runner(request).spawn_initial(task["id"], task["engagement_id"], task["message"])
    await asyncio.sleep(0)
    return _task_payload(db, _get_task(db, task["id"]))


@app.post("/api/dialogs/select-directory")
def select_directory(body: DirectoryDialogRequest | None = None):
    try:
        import tkinter as tk
        from tkinter import filedialog
    except Exception as exc:
        raise HTTPException(status_code=501, detail=f"当前环境无法打开文件夹选择器：{exc}") from exc
    initial = Path((body.initial_dir if body and body.initial_dir else str(Path.home()))).expanduser()
    with _dialog_lock:
        try:
            root = tk.Tk()
        except Exception as exc:
            raise HTTPException(status_code=501, detail=f"无法创建文件对话框：{exc}") from exc
        root.withdraw()
        root.attributes("-topmost", True)
        try:
            selected = filedialog.askdirectory(
                parent=root,
                title="选择导出文件夹",
                initialdir=str(initial if initial.is_dir() else Path.home()),
                mustexist=True,
            )
        finally:
            root.destroy()
    return {"path": selected or ""}


@app.post("/api/sheets/{sheet_id}/export")
def export_sheet_endpoint(sheet_id: str, request: Request, body: ExportRequest | None = None):
    db = _db(request)
    _, task = _get_sheet_row(db, sheet_id)
    sheet = get_sheet(db, task["id"])
    if sheet is None or sheet["id"] != sheet_id:
        raise HTTPException(status_code=404, detail="提示单不存在")
    target_dir = Path(body.target_dir).expanduser() if body and body.target_dir else None
    try:
        result = export_sheet(db, settings.data_dir, task["engagement_id"], sheet, target_dir=target_dir)
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.update("audit_tasks", task["id"], {
        "status": "exported",
        "updated_at": utcnow(),
        "completed_at": utcnow(),
    })
    return result


@app.post("/api/mock/reset")
async def reset_mock(
    request: Request,
    force_persistent_difference: bool = False,
    force_tool_error: bool = False,
    confirmations_scenario: str | None = None,
):
    try:
        result = await reset_bank_mock_async(force_persistent_difference, force_tool_error, settings.data_dir)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"mock reset 失败：{exc}") from exc
    confirmations = None
    if confirmations_scenario is not None:
        try:
            confirmations = await reset_confirmations_async(
                settings.default_engagement_id, confirmations_scenario, settings.data_dir
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"confirmations 场景重置失败：{exc}") from exc
    db = _db(request)
    db.append_event(
        engagement_id=settings.default_engagement_id,
        task_id=None,
        actor="human",
        event_type="mock.reset",
        payload={
            "force_persistent_difference": force_persistent_difference,
            "force_tool_error": force_tool_error,
            "confirmations_scenario": confirmations_scenario,
        },
    )
    return {"ok": True, "result": result, "confirmations": confirmations}


@app.get("/api/standards/search")
def standards_search(request: Request, q: str, top_k: int = 5):
    db = _db(request)
    if not q.strip():
        raise HTTPException(status_code=400, detail="查询不能为空")
    hits = retrieve(db, q, top_k=max(1, min(top_k, 10)), include_below_threshold=True)
    return {"query": q, "hits": hits}


@app.exception_handler(Exception)
async def unhandled_exception(request: Request, exc: Exception):
    logger.exception("unhandled error on %s", request.url.path)
    return JSONResponse(status_code=500, content={"detail": "服务内部错误", "error": str(exc)})


frontend_dist = settings.frontend_dist
if (frontend_dist / "assets").exists():
    app.mount("/assets", StaticFiles(directory=frontend_dist / "assets"), name="assets")


@app.get("/{path:path}")
def spa(path: str):
    if path.startswith("api/"):
        raise HTTPException(status_code=404, detail="接口不存在")
    candidate = frontend_dist / path
    if candidate.is_file():
        return FileResponse(candidate)
    index = frontend_dist / "index.html"
    if index.exists():
        return FileResponse(index)
    return JSONResponse(status_code=200, content={
        "app": "AuditSage",
        "message": "前端尚未构建。开发时请运行 npm run dev，或先构建 frontend/dist。",
        "docs": "/docs",
    })
