from __future__ import annotations

import inspect
import json
from datetime import datetime, timezone
from typing import Any

from langgraph.types import interrupt

from app.agents.state import AuditState
from app.config import Settings
from app.db import Database, new_id, utcnow
from app.llm import canonical_specialist, classify_rules, get_llm, intent_prompt, parse_json_object, plan_rules
from app.rag.retriever import query_supported, retrieve
from app.services.prompt_sheets import build_sheet, save_sheet
from app.specialists.base import SpecialistContext, SpecialistResult, jsonable
from app.specialists.registry import SPECIALISTS


def _as_float(value: Any, default: float = 0.0) -> float:
    if value in (None, ""):
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _now_slug() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def _normalize_finding(
    finding: dict[str, Any],
    procedure_id: str | None = None,
    workpaper_id: str | None = None,
) -> dict[str, Any]:
    item = dict(finding)
    item["source"] = str(item.get("source") or "rule")
    item["code"] = str(item.get("code") or "UNNAMED_FINDING")
    item["severity"] = str(item.get("severity") or "warning")
    item["message"] = str(item.get("message") or "")
    item["evidence_ref"] = item.get("evidence_ref")
    item["procedure_id"] = item.get("procedure_id") or procedure_id
    item["workpaper_id"] = item.get("workpaper_id") or workpaper_id
    item["amount"] = None if item.get("amount") is None else _as_float(item.get("amount"))
    item["retryable"] = bool(item.get("retryable", False))
    return jsonable(item)


class GraphNodes:
    def __init__(self, db: Database, settings: Settings, specialists: dict[str, Any] | None = None):
        self.db = db
        self.settings = settings
        self.specialists = dict(specialists) if specialists is not None else dict(SPECIALISTS)

    def _task(self, task_id: str) -> dict[str, Any]:
        task = self.db.fetchone("SELECT * FROM audit_tasks WHERE id = ?", (task_id,))
        if task is None:
            raise RuntimeError(f"task not found: {task_id}")
        return task

    def _engagement(self, task: dict[str, Any]) -> dict[str, Any]:
        engagement = self.db.fetchone("SELECT * FROM audit_engagements WHERE id = ?", (task["engagement_id"],))
        if engagement is None:
            raise RuntimeError(f"engagement not found: {task['engagement_id']}")
        return engagement

    def _set_task(self, task_id: str, **fields: Any) -> None:
        fields["updated_at"] = utcnow()
        self.db.update("audit_tasks", task_id, fields)

    def _event(self, task: dict[str, Any], actor: str, event_type: str, payload: dict[str, Any] | None = None) -> None:
        self.db.append_event(
            engagement_id=task["engagement_id"],
            task_id=task["id"],
            actor=actor,
            event_type=event_type,
            payload=payload or {},
        )

    def _snapshot(self, task: dict[str, Any], node: str, data: Any) -> str:
        directory = self.settings.data_dir / "engagements" / task["engagement_id"] / "runs" / task["id"]
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{node}_{_now_slug()}.json"
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        return str(path)

    def _start_run(
        self,
        task: dict[str, Any],
        node: str,
        actor: str,
        model: str,
        input_ref: str | None = None,
    ) -> tuple[str, str]:
        run_id = new_id("run")
        started = utcnow()
        self.db.insert("agent_runs", {
            "id": run_id,
            "task_id": task["id"],
            "node": node,
            "actor": actor,
            "model": model,
            "status": "running",
            "input_ref": input_ref,
            "output_ref": None,
            "token_usage_json": None,
            "error_json": None,
            "started_at": started,
            "ended_at": None,
            "duration_ms": None,
        })
        return run_id, started

    def _end_run(self, run_id: str, started: str, status: str, output_ref: str | None = None, error: str | None = None) -> None:
        start_dt = datetime.fromisoformat(started)
        end_dt = datetime.now(timezone.utc)
        self.db.update("agent_runs", run_id, {
            "status": status,
            "output_ref": output_ref,
            "error_json": {"message": error} if error else None,
            "ended_at": end_dt.isoformat(),
            "duration_ms": int((end_dt - start_dt).total_seconds() * 1000),
        })

    def _specialist(self, name: str) -> Any:
        specialist = self.specialists.get(name)
        if specialist is None:
            raise RuntimeError(f"未知专员：{name}")
        return specialist

    def _procedures(self, task_id: str) -> list[dict[str, Any]]:
        return self.db.fetchall(
            "SELECT * FROM audit_procedures WHERE task_id = ? ORDER BY order_index",
            (task_id,),
        )

    def _procedure(self, task_id: str, procedure_id: str | None) -> dict[str, Any] | None:
        if not procedure_id:
            return None
        return self.db.fetchone(
            "SELECT * FROM audit_procedures WHERE task_id = ? AND id = ?",
            (task_id, procedure_id),
        )

    def _current_procedure(self, task: dict[str, Any], state: AuditState) -> dict[str, Any]:
        procedure = self._procedure(task["id"], state.get("active_procedure_id"))
        if procedure is not None:
            return procedure
        procedures = self._procedures(task["id"])
        if not procedures:
            raise RuntimeError("任务没有可执行的审计程序")
        return procedures[0]

    def _set_procedure_status(self, procedure_id: str, status: str) -> None:
        self.db.update("audit_procedures", procedure_id, {"status": status, "updated_at": utcnow()})

    def _write_findings(self, task: dict[str, Any], findings: list[dict[str, Any]]) -> None:
        self.db.execute("DELETE FROM findings WHERE task_id = ?", (task["id"],))
        for finding in findings:
            self.db.insert("findings", {
                "id": new_id("find"),
                "task_id": task["id"],
                "procedure_id": finding.get("procedure_id"),
                "workpaper_id": finding.get("workpaper_id"),
                "source": finding["source"],
                "code": finding["code"],
                "severity": finding["severity"],
                "message": finding["message"],
                "evidence_ref": finding.get("evidence_ref"),
                "amount": finding.get("amount"),
                "retryable": 1 if finding.get("retryable") else 0,
                "status": "open",
                "created_at": utcnow(),
            })

    def _write_review_decision(
        self,
        task: dict[str, Any],
        review: dict[str, Any],
        scope: str,
        procedure_id: str | None = None,
    ) -> None:
        self.db.insert("review_decisions", {
            "id": new_id("review"),
            "task_id": task["id"],
            "scope": scope,
            "procedure_id": procedure_id,
            "decision": review["decision"],
            "findings_count": review.get("findings_count", 0),
            "blocking_count": review.get("blocking_count", 0),
            "retry_count": review.get("retry_count", 0),
            "reviewer": review.get("reviewer", "rule_engine"),
            "payload_json": review,
            "created_at": utcnow(),
        })

    def _citations_for_task(self, task_id: str) -> list[dict[str, Any]]:
        rows = self.db.fetchall(
            "SELECT c.*, s.title AS title FROM citations c "
            "LEFT JOIN standards_chunks s ON s.chunk_id = c.chunk_id "
            "WHERE c.task_id = ? ORDER BY c.rowid",
            (task_id,),
        )
        citations = []
        for row in rows:
            citation = dict(row)
            citation["title"] = citation.get("title") or citation["standard_id"]
            citation["label"] = f"[{citation['standard_id']}-{citation['version']} {citation['article']}]"
            citation.pop("created_at", None)
            citations.append(citation)
        return citations

    def _procedure_has_citations(self, task_id: str, procedure_id: str) -> bool:
        return self.db.fetchone(
            "SELECT 1 AS ok FROM citations WHERE task_id = ? AND procedure_id = ? LIMIT 1",
            (task_id, procedure_id),
        ) is not None

    @staticmethod
    def _plan_errors(plan: dict[str, Any], specialists: dict[str, Any]) -> list[str]:
        if not isinstance(plan, dict):
            return ["计划必须是对象"]
        procedures = plan.get("procedures")
        if not isinstance(procedures, list) or not procedures:
            return ["计划没有可执行的程序"]
        errors = []
        for index, procedure in enumerate(procedures, start=1):
            if not isinstance(procedure, dict):
                errors.append(f"第 {index} 个程序格式不正确")
                continue
            name = procedure.get("specialist") or procedure.get("name")
            if not name:
                errors.append(f"第 {index} 个程序未指定专员")
            elif name not in specialists:
                errors.append(f"第 {index} 个程序使用未知专员：{name}")
        return errors

    @staticmethod
    def _normalize_plan(plan: dict[str, Any]) -> dict[str, Any]:
        normalized = dict(plan)
        procedures = []
        seen_ids: set[str] = set()
        for index, procedure in enumerate(plan.get("procedures", []), start=1):
            item = dict(procedure)
            base_id = str(item.get("id") or f"proc_{index}")
            procedure_id = base_id
            suffix = 2
            while procedure_id in seen_ids:
                procedure_id = f"{base_id}_{suffix}"
                suffix += 1
            seen_ids.add(procedure_id)
            item["id"] = procedure_id
            item["specialist"] = str(item.get("specialist") or item.get("name"))
            item["objective"] = str(item.get("objective") or "执行审计程序并形成底稿记录")
            procedures.append(item)
        normalized["procedures"] = procedures
        return normalized

    def receive_report(self, state: AuditState) -> dict[str, Any]:
        task = self._task(state["task_id"])
        engagement = self._engagement(task)
        run_id, started = self._start_run(task, "receive_report", "main", "none", task["message"])
        try:
            self._set_task(task["id"], status="parsing")
            self._event(task, "system", "step.started", {"node": "receive_report", "documents": len(self._documents(task))})
            self._event(task, "system", "task.received", {"message": task["message"], "client": engagement["client_name"]})
            self._end_run(run_id, started, "succeeded")
            return {"engagement_id": task["engagement_id"], "retry_count": 0, "findings": [], "citations": []}
        except Exception as exc:
            self._end_run(run_id, started, "failed", error=str(exc))
            raise

    def _documents(self, task: dict[str, Any]) -> list[dict[str, Any]]:
        return self.db.fetchall(
            "SELECT * FROM engagement_documents WHERE engagement_id = ? ORDER BY filename",
            (task["engagement_id"],),
        )

    def classify_intent(self, state: AuditState) -> dict[str, Any]:
        task = self._task(state["task_id"])
        rules = {**classify_rules(task["message"]), "message": task["message"]}
        intent = rules
        source = "rules"
        model = "rules"
        run_id, started = self._start_run(task, "classify_intent", "main", self.settings.model if self.settings.llm_mode == "ollama" else "rules", task["message"])
        if self.settings.llm_mode == "ollama":
            try:
                llm = get_llm(self.settings)
                health = llm.health()
                if not health.get("ok") or not health.get("active_model"):
                    raise RuntimeError("本地模型未就绪")
                system, user = intent_prompt(task["message"])
                result = llm.chat_json(system, user)
                payload = parse_json_object(result.text)
                candidate = self._validate_intent(payload, task["message"])
                if candidate["task_type"] == "complex" and not candidate["procedures"] and rules["procedures"]:
                    candidate["procedures"] = rules["procedures"]
                if candidate["task_type"] == "simple" and rules["task_type"] == "complex":
                    candidate = rules
                if candidate["confidence"] <= 0:
                    candidate["confidence"] = (
                        rules["confidence"] if rules["task_type"] == candidate["task_type"] else 0.6
                    )
                intent = candidate
                source = "llm"
                model = result.model + ("/fallback" if result.fallback else "")
            except Exception as exc:
                self._event(task, "system", "intent.fallback", {"reason": str(exc), "source": "rules"})
        try:
            self._set_task(task["id"], type=intent["task_type"], intent_json=intent, status="classified")
            self._event(task, "agent", "task.classified", {
                "task_type": intent["task_type"],
                "confidence": intent.get("confidence"),
                "reason": intent.get("reason"),
                "source": source,
            })
            output_ref = self._snapshot(task, "intent", intent)
            self._end_run(run_id, started, "succeeded", output_ref=output_ref)
            return {"task_type": intent["task_type"], "intent": intent}
        except Exception as exc:
            self._end_run(run_id, started, "failed", error=str(exc))
            raise

    @staticmethod
    def _validate_intent(payload: dict[str, Any], message: str) -> dict[str, Any]:
        task_type = str(payload.get("task_type", "")).lower()
        if task_type not in {"simple", "complex"}:
            raise ValueError("task_type must be simple or complex")
        raw_procedures = payload.get("procedures") or []
        procedures: list[dict[str, Any]] = []
        seen_names: set[str] = set()
        if isinstance(raw_procedures, list):
            for procedure in raw_procedures:
                candidate = None
                if isinstance(procedure, dict) and procedure.get("name"):
                    candidate = procedure
                elif isinstance(procedure, str):
                    candidate = {"name": procedure}
                if candidate is None:
                    continue
                name = canonical_specialist(str(candidate.get("name")))
                if name is None or name in seen_names:
                    continue
                seen_names.add(name)
                procedures.append({**candidate, "name": name})
        confidence = _as_float(payload.get("confidence"), 0.0)
        if confidence > 1:
            confidence = confidence / 100
        if task_type == "simple":
            procedures = []
        return {
            "task_type": task_type,
            "confidence": round(max(0.0, min(confidence, 1.0)), 3),
            "reason": str(payload.get("reason") or ""),
            "procedures": procedures,
            "missing_info": payload.get("missing_info") or [],
            "message": message,
        }

    def decompose_task(self, state: AuditState) -> dict[str, Any]:
        task = self._task(state["task_id"])
        intent = state.get("intent") or {}
        run_id, started = self._start_run(task, "decompose_task", "main", "rules", task["message"])
        try:
            plan = plan_rules(intent)
            self._save_plan(task, plan, confirmed=False)
            self._set_task(task["id"], plan_json=plan, status="awaiting_plan_confirmation")
            self._event(task, "agent", "plan.proposed", {"plan": plan})
            output_ref = self._snapshot(task, "plan", plan)
            self._end_run(run_id, started, "succeeded", output_ref=output_ref)
            return {"plan": plan}
        except Exception as exc:
            self._end_run(run_id, started, "failed", error=str(exc))
            raise

    def _save_plan(self, task: dict[str, Any], plan: dict[str, Any], confirmed: bool) -> None:
        row = self.db.fetchone("SELECT MAX(version) AS version FROM task_plans WHERE task_id = ?", (task["id"],))
        version = (row["version"] or 0) + 1 if row else 1
        self.db.insert("task_plans", {
            "id": new_id("plan"),
            "task_id": task["id"],
            "version": version,
            "procedures_json": plan,
            "confirmed_by": "auditor" if confirmed else None,
            "confirmed_at": utcnow() if confirmed else None,
            "created_at": utcnow(),
        })
        if confirmed:
            self.db.update("audit_tasks", task["id"], {"plan_json": plan, "updated_at": utcnow()})

    def await_plan_confirmation(self, state: AuditState) -> dict[str, Any]:
        task = self._task(state["task_id"])
        plan = state.get("plan") or json.loads(task.get("plan_json") or "{}")
        plan_error = str(state.get("dispatch_error") or "")
        while True:
            self._set_task(task["id"], status="awaiting_plan_confirmation")
            decision = interrupt({
                "type": "plan_confirmation",
                "task_id": task["id"],
                "plan": plan,
                "error": plan_error,
                "message": "复杂任务已拆解，请确认计划后执行。",
            })
            if not isinstance(decision, dict):
                decision = {"action": "cancel"}
            action = decision.get("action")
            if action == "edit":
                edited = decision.get("plan")
                if not isinstance(edited, dict):
                    continue
                plan = edited
                plan_error = ""
                self._event(task, "human", "plan.edited", {"plan": plan})
            if action == "cancel":
                self._set_task(task["id"], status="cancelled", completed_at=utcnow())
                self._event(task, "human", "plan.cancelled", {})
                return {"cancelled": True}
            errors = self._plan_errors(plan, self.specialists)
            if errors:
                plan_error = "；".join(errors)
                self._event(task, "system", "plan.rejected", {"errors": errors, "plan": plan})
                continue
            self._save_plan(task, plan, confirmed=True)
            self._set_task(task["id"], status="running", plan_json=plan)
            self._event(task, "human", "plan.confirmed", {"plan": plan})
            return {"plan": plan, "plan_confirmed": True, "cancelled": False, "dispatch_error": ""}

    def retrieve_standards(self, state: AuditState) -> dict[str, Any]:
        task = self._task(state["task_id"])
        run_id, started = self._start_run(task, "retrieve_standards", "main", "none", task["message"])
        try:
            if state.get("task_type") == "complex":
                procedure = self._current_procedure(task, state)
                procedure_id = procedure["id"]
                specialist = self._specialist(procedure["specialist"])
                hint = str(getattr(specialist, "retrieval_hint", "") or "")
                query = f"{task['message']} {procedure['objective']} {hint}".strip()
                citations = retrieve(self.db, query, top_k=6) if query_supported(query) else []
                self.db.execute(
                    "DELETE FROM citations WHERE task_id = ? AND procedure_id = ?",
                    (task["id"], procedure_id),
                )
                for citation in citations:
                    self.db.insert("citations", {
                        "id": new_id("cit"),
                        "task_id": task["id"],
                        "procedure_id": procedure_id,
                        "standard_id": citation["standard_id"],
                        "version": citation["version"],
                        "article": citation["article"],
                        "excerpt": citation["excerpt"],
                        "source_url": citation["source_url"],
                        "chunk_id": citation["chunk_id"],
                        "effective_date": citation["effective_date"],
                        "created_at": utcnow(),
                    })
                procedure_citations = dict(state.get("procedure_citations") or {})
                procedure_citations[procedure_id] = citations
                all_citations = self._citations_for_task(task["id"])
                self._set_task(task["id"], citations_json=all_citations, status="running")
                self._event(task, "agent", "standards.retrieved", {
                    "query": query,
                    "procedure_id": procedure_id,
                    "chunks": [citation["chunk_id"] for citation in citations],
                    "no_evidence": not citations,
                })
                self._event(task, "agent", "retrieval.finished", {
                    "procedure_id": procedure_id,
                    "chunks": [citation["chunk_id"] for citation in citations],
                    "no_evidence": not citations,
                })
                output_ref = self._snapshot(task, "citations", all_citations)
                self._end_run(run_id, started, "succeeded", output_ref=output_ref)
                return {
                    "citations": citations,
                    "procedure_citations": procedure_citations,
                    "no_evidence": not citations,
                }

            query = task["message"]
            citations = retrieve(self.db, query, top_k=6) if query_supported(query) else []
            no_evidence = not citations
            self.db.execute("DELETE FROM citations WHERE task_id = ?", (task["id"],))
            for citation in citations:
                self.db.insert("citations", {
                    "id": new_id("cit"),
                    "task_id": task["id"],
                    "standard_id": citation["standard_id"],
                    "version": citation["version"],
                    "article": citation["article"],
                    "excerpt": citation["excerpt"],
                    "source_url": citation["source_url"],
                    "chunk_id": citation["chunk_id"],
                    "effective_date": citation["effective_date"],
                    "created_at": utcnow(),
                })
            self._set_task(task["id"], citations_json=citations, status="running")
            self._event(task, "agent", "standards.retrieved", {
                "query": query,
                "chunks": [citation["chunk_id"] for citation in citations],
                "no_evidence": no_evidence,
            })
            self._event(task, "agent", "retrieval.finished", {
                "chunks": [citation["chunk_id"] for citation in citations],
                "no_evidence": no_evidence,
            })
            output_ref = self._snapshot(task, "citations", citations)
            self._end_run(run_id, started, "succeeded", output_ref=output_ref)
            return {"citations": citations, "no_evidence": no_evidence}
        except Exception as exc:
            self._end_run(run_id, started, "failed", error=str(exc))
            raise

    def dispatch(self, state: AuditState) -> dict[str, Any]:
        task = self._task(state["task_id"])
        run_id, started = self._start_run(task, "dispatch", "dispatch", "none")
        try:
            plan = state.get("plan") or {}
            errors = self._plan_errors(plan, self.specialists)
            if errors:
                message = "；".join(errors)
                self._set_task(task["id"], status="awaiting_plan_confirmation")
                self._event(task, "system", "plan.rejected", {"errors": errors, "plan": plan})
                self._end_run(run_id, started, "failed", error=message)
                return {"dispatch_error": message, "plan_confirmed": False}

            plan = self._normalize_plan(plan)
            procedures = plan["procedures"]
            taken = {
                row["id"]
                for row in self.db.fetchall(
                    "SELECT id FROM audit_procedures WHERE task_id != ?",
                    (task["id"],),
                )
            }
            suffix = task["id"].removeprefix("task_")
            for procedure in procedures:
                if procedure["id"] not in taken:
                    taken.add(procedure["id"])
                    continue
                base_id = procedure["id"]
                candidate = f"{base_id}_{suffix}"
                counter = 2
                while candidate in taken:
                    candidate = f"{base_id}_{suffix}_{counter}"
                    counter += 1
                procedure["id"] = candidate
                taken.add(candidate)
            engagement = self._engagement(task)
            version_row = self.db.fetchone("SELECT MAX(version) AS version FROM task_plans WHERE task_id = ?", (task["id"],))
            plan_version = int(version_row["version"] or 1) if version_row else 1
            materiality = {
                "overall_materiality": engagement.get("overall_materiality"),
                "performance_materiality": engagement.get("performance_materiality"),
                "trivial_threshold": engagement.get("trivial_threshold"),
                "basis": engagement.get("materiality_basis"),
            }

            self.db.execute("DELETE FROM audit_procedures WHERE task_id = ?", (task["id"],))
            self.db.execute("DELETE FROM findings WHERE task_id = ?", (task["id"],))
            self.db.execute("DELETE FROM review_decisions WHERE task_id = ?", (task["id"],))
            for index, procedure in enumerate(procedures):
                specialist = self._specialist(procedure["specialist"])
                self.db.insert("audit_procedures", {
                    "id": procedure["id"],
                    "engagement_id": task["engagement_id"],
                    "task_id": task["id"],
                    "plan_version": plan_version,
                    "specialist": procedure["specialist"],
                    "area": getattr(specialist, "area", procedure["specialist"]),
                    "objective": procedure["objective"],
                    "assertions_json": procedure.get("assertions") or [],
                    "risk_level": procedure.get("risk_level") or "medium",
                    "materiality_json": materiality,
                    "status": "planned",
                    "order_index": index,
                    "created_at": utcnow(),
                    "updated_at": utcnow(),
                })

            self._set_task(task["id"], status="running", plan_json=plan)
            self._event(task, "agent", "task.dispatched", {
                "specialists": [procedure["specialist"] for procedure in procedures],
                "procedure_count": len(procedures),
                "procedures": [procedure["id"] for procedure in procedures],
            })
            self._end_run(run_id, started, "succeeded")
            return {
                "plan": plan,
                "active_procedure_id": procedures[0]["id"],
                "procedure_index": 0,
                "procedure_results": {},
                "procedure_citations": {},
                "procedure_retry_counts": {procedure["id"]: 0 for procedure in procedures},
                "retry_targets": [],
                "workpapers": [],
                "dispatch_error": "",
                "procedures_done": False,
                "bank_result": {},
                "findings": [],
                "review": {},
                "citations": [],
                "no_evidence": False,
            }
        except Exception as exc:
            self._end_run(run_id, started, "failed", error=str(exc))
            raise

    async def run_procedure(self, state: AuditState) -> dict[str, Any]:
        task = self._task(state["task_id"])
        procedure = self._current_procedure(task, state)
        procedure_id = procedure["id"]
        specialist = self._specialist(procedure["specialist"])
        attempt = int((state.get("procedure_retry_counts") or {}).get(procedure_id, 0))
        citations = (state.get("procedure_citations") or {}).get(procedure_id) or state.get("citations") or []
        engagement = self._engagement(task)
        ctx = SpecialistContext(
            db=self.db,
            settings=self.settings,
            task=task,
            engagement=engagement,
            procedure=procedure,
            attempt=attempt,
            citations=citations,
        )
        run_id, started = self._start_run(
            task,
            "run_procedure",
            procedure["specialist"],
            "none",
            procedure["objective"],
        )
        try:
            self._set_procedure_status(procedure_id, "running")
            self._event(task, "agent", "procedure.started", {
                "procedure_id": procedure_id,
                "specialist": procedure["specialist"],
                "attempt": attempt,
            })
            try:
                outcome = specialist.execute(ctx)
                if inspect.isawaitable(outcome):
                    outcome = await outcome
                if not isinstance(outcome, SpecialistResult):
                    raise TypeError("专员 execute 必须返回 SpecialistResult")
                result = outcome
            except Exception as exc:
                result = SpecialistResult(
                    status="failed",
                    summary=f"{getattr(specialist, 'area', procedure['specialist'])}执行失败",
                    findings=[{
                        "source": "rule",
                        "code": "SPECIALIST_EXECUTION_ERROR",
                        "severity": "blocking",
                        "message": f"专员执行异常：{exc}",
                        "evidence_ref": f"specialist:{procedure['specialist']}",
                        "procedure_id": procedure_id,
                        "workpaper_id": None,
                        "amount": None,
                        "retryable": True,
                    }],
                    metrics={"error": str(exc)},
                    result_json={"error": str(exc)},
                )

            payload = result.to_dict()
            run_status = "succeeded" if result.status in {"succeeded", "partial"} else "failed"
            self.db.insert("procedure_results", {
                "id": new_id("pres"),
                "procedure_id": procedure_id,
                "attempt": attempt,
                "status": result.status,
                "summary": result.summary,
                "result_json": payload,
                "evidence_refs_json": [item.get("source") for item in result.evidence],
                "created_at": utcnow(),
            })
            self.db.insert("subagent_results", {
                "id": new_id("sub"),
                "task_id": task["id"],
                "procedure_id": procedure_id,
                "specialist": procedure["specialist"],
                "status": run_status,
                "summary": result.summary,
                "evidence_refs_json": [item.get("source") for item in result.evidence],
                "output_json": payload,
                "created_at": utcnow(),
            })
            for call in result.metrics.get("tool_calls", []) or []:
                if isinstance(call, dict):
                    event_type = "tool.error" if call.get("status") == "error" else "tool.called"
                    self._event(task, "agent", event_type, call)
            self._event(task, "agent", "subagent.completed", {
                "specialist": procedure["specialist"],
                "procedure_id": procedure_id,
                "status": run_status,
                "summary": result.summary,
                "attempt": attempt,
            })
            self._event(task, "agent", "procedure.completed", {
                "procedure_id": procedure_id,
                "specialist": procedure["specialist"],
                "status": result.status,
                "attempt": attempt,
            })
            self._set_task(task["id"], status="running", subagent_json=payload)

            results = dict(state.get("procedure_results") or {})
            results[procedure_id] = payload
            workpapers = list(state.get("workpapers") or [])
            workpapers = [item for item in workpapers if item.get("procedure_id") != procedure_id]
            workpapers.append({
                "procedure_id": procedure_id,
                "specialist": procedure["specialist"],
                "status": "draft",
                "summary": result.summary,
                "section_count": len(result.workpaper_sections),
                "attempt": attempt,
            })
            update: dict[str, Any] = {
                "procedure_results": results,
                "workpapers": workpapers,
                "no_evidence": False,
            }
            if procedure["specialist"] == "bank_confirmation" and result.result_json:
                update["bank_result"] = result.result_json
            output_ref = self._snapshot(task, f"procedure_{procedure_id}", payload)
            self._end_run(run_id, started, run_status, output_ref=output_ref, error=str(result.metrics.get("error") or "") or None)
            return update
        except Exception as exc:
            self._event(task, "agent", "tool.error", {"tool": procedure["specialist"], "procedure_id": procedure_id, "error": str(exc)})
            self._end_run(run_id, started, "failed", error=str(exc))
            raise

    def review_procedure(self, state: AuditState) -> dict[str, Any]:
        task = self._task(state["task_id"])
        procedure = self._current_procedure(task, state)
        procedure_id = procedure["id"]
        specialist = self._specialist(procedure["specialist"])
        run_id, started = self._start_run(task, "review_procedure", "review", "rules")
        try:
            payload = (state.get("procedure_results") or {}).get(procedure_id)
            result = SpecialistResult.from_dict(payload) if isinstance(payload, dict) else SpecialistResult(
                status="failed",
                summary="缺少程序执行结果",
            )
            ctx = SpecialistContext(
                db=self.db,
                settings=self.settings,
                task=task,
                engagement=self._engagement(task),
                procedure=procedure,
                attempt=int((state.get("procedure_retry_counts") or {}).get(procedure_id, 0)),
                citations=(state.get("procedure_citations") or {}).get(procedure_id) or [],
            )
            findings = self._procedure_findings(specialist, ctx, result, procedure_id)
            kept = [
                finding for finding in (state.get("findings") or [])
                if finding.get("procedure_id") != procedure_id
            ]
            findings_all = kept + findings
            blocking = [item for item in findings_all if item["severity"] == "blocking"]
            procedure_blocking = [item for item in findings if item["severity"] == "blocking"]
            retryable_blocking = [item for item in procedure_blocking if item.get("retryable")]
            retry_count = int((state.get("procedure_retry_counts") or {}).get(procedure_id, 0))
            will_retry = (
                bool(procedure_blocking)
                and len(retryable_blocking) == len(procedure_blocking)
                and retry_count < 2
            )
            needs_human = bool(procedure_blocking) and not will_retry
            decision = "fail" if procedure_blocking else "pass"
            review = {
                "decision": decision,
                "scope": "procedure",
                "procedure_id": procedure_id,
                "reviewer": f"specialist:{procedure['specialist']}.review",
                "findings_count": len(findings),
                "blocking_count": len(procedure_blocking),
                "retry_count": retry_count,
                "will_retry": will_retry,
                "needs_human": needs_human,
                "pending": [item["message"] for item in findings if item["severity"] != "info"],
            }
            self._write_findings(task, findings_all)
            self._write_review_decision(task, review, "procedure", procedure_id)
            procedure_status = "passed" if not procedure_blocking else ("retry_pending" if will_retry else "awaiting_human")
            self._set_procedure_status(procedure_id, procedure_status)
            task_status = "running" if not procedure_blocking else ("retry_pending" if will_retry else "awaiting_human")
            self._set_task(task["id"], review_json=review, status=task_status)
            self._event(task, "agent", f"review.{'passed' if decision == 'pass' else 'failed'}", {
                "scope": "procedure",
                "procedure_id": procedure_id,
                "decision": decision,
                "blocking_count": len(procedure_blocking),
            })
            self._event(task, "agent", "procedure.reviewed", {
                "procedure_id": procedure_id,
                "decision": decision,
                "will_retry": will_retry,
                "needs_human": needs_human,
            })
            output_ref = self._snapshot(task, f"review_{procedure_id}", review)
            self._end_run(run_id, started, "succeeded", output_ref=output_ref)
            return {
                "findings": findings_all,
                "review": review,
                "procedure_review": review,
                "procedure_decision": "advance" if not procedure_blocking else ("retry" if will_retry else "human"),
                "will_retry": will_retry,
                "needs_human": needs_human,
                "retry_targets": [procedure_id] if will_retry else [],
            }
        except Exception as exc:
            self._end_run(run_id, started, "failed", error=str(exc))
            raise

    def _procedure_findings(
        self,
        specialist: Any,
        ctx: SpecialistContext,
        result: SpecialistResult,
        procedure_id: str,
    ) -> list[dict[str, Any]]:
        findings = [dict(item) for item in result.findings]
        try:
            reviewed = specialist.review(ctx, result)
            findings.extend(dict(item) for item in reviewed or [])
        except Exception as exc:
            findings.append({
                "source": "rule",
                "code": "SPECIALIST_REVIEW_ERROR",
                "severity": "blocking",
                "message": f"专员复核异常：{exc}",
                "evidence_ref": f"specialist:{getattr(specialist, 'name', 'unknown')}",
                "procedure_id": procedure_id,
                "workpaper_id": None,
                "amount": None,
                "retryable": False,
            })
        if result.status not in {"succeeded", "partial"} and not any(
            str(item.get("severity") or "").lower() == "blocking" for item in findings
        ):
            findings.append({
                "source": "rule",
                "code": "SPECIALIST_FAILED",
                "severity": "blocking",
                "message": f"专员执行失败：{result.summary or result.status}",
                "evidence_ref": f"specialist:{getattr(specialist, 'name', 'unknown')}",
                "procedure_id": procedure_id,
                "workpaper_id": None,
                "amount": None,
                "retryable": False,
            })
        normalized = []
        seen: set[tuple[str, str, str | None]] = set()
        for finding in findings:
            item = _normalize_finding(finding, procedure_id=procedure_id)
            key = (item["code"], item["message"], item.get("evidence_ref"))
            if key in seen:
                continue
            seen.add(key)
            normalized.append(item)
        return normalized

    def advance_procedure(self, state: AuditState) -> dict[str, Any]:
        task = self._task(state["task_id"])
        run_id, started = self._start_run(task, "advance_procedure", "main", "none")
        try:
            current_id = state.get("active_procedure_id")
            retry_targets = [
                procedure_id for procedure_id in (state.get("retry_targets") or [])
                if procedure_id != current_id and self._procedure(task["id"], procedure_id)
            ]
            next_procedure = None
            if retry_targets:
                next_procedure = self._procedure(task["id"], retry_targets[0])
            else:
                next_procedure = next(
                    (procedure for procedure in self._procedures(task["id"]) if procedure["status"] not in {"passed", "skipped"}),
                    None,
                )
            if next_procedure is None:
                self._event(task, "agent", "procedures.completed", {"procedure_count": len(self._procedures(task["id"]))})
                self._end_run(run_id, started, "succeeded")
                return {
                    "procedures_done": True,
                    "retry_targets": [],
                    "procedure_index": len(self._procedures(task["id"])),
                }
            index = int(next_procedure["order_index"])
            self._event(task, "agent", "procedure.advanced", {
                "procedure_id": next_procedure["id"],
                "order_index": index,
                "remaining_retry_targets": retry_targets,
            })
            self._end_run(run_id, started, "succeeded")
            return {
                "active_procedure_id": next_procedure["id"],
                "procedure_index": index,
                "retry_targets": retry_targets,
                "procedures_done": False,
            }
        except Exception as exc:
            self._end_run(run_id, started, "failed", error=str(exc))
            raise

    def aggregate(self, state: AuditState) -> dict[str, Any]:
        task = self._task(state["task_id"])
        run_id, started = self._start_run(task, "aggregate", "main", "none")
        try:
            procedures = self._procedures(task["id"])
            passed = sum(1 for procedure in procedures if procedure["status"] == "passed")
            summary = f"审计程序 {len(procedures)} 个，已通过 {passed} 个"
            bank_result = state.get("bank_result") or {}
            if bank_result.get("summary"):
                summary = f"{summary}；{bank_result['summary']}"
            citations = self._citations_for_task(task["id"])
            self._set_task(task["id"], citations_json=citations)
            self._event(task, "agent", "subagent.aggregated", {
                "summary": summary,
                "procedure_count": len(procedures),
                "passed_count": passed,
            })
            self._end_run(run_id, started, "succeeded")
            return {"citations": citations, "no_evidence": not citations}
        except Exception as exc:
            self._end_run(run_id, started, "failed", error=str(exc))
            raise

    def cross_foot(self, state: AuditState) -> dict[str, Any]:
        task = self._task(state["task_id"])
        run_id, started = self._start_run(task, "cross_foot", "main", "rules")
        try:
            findings = list(state.get("findings") or [])
            bank_result = state.get("bank_result") or {}
            bank_procedure = next(
                (procedure for procedure in self._procedures(task["id"]) if procedure["specialist"] == "bank_confirmation"),
                None,
            )
            bank_procedure_id = bank_procedure["id"] if bank_procedure else state.get("active_procedure_id")
            if bank_result.get("error"):
                if not any(
                    item.get("code") == "MCP_TOOL_ERROR" and item.get("procedure_id") == bank_procedure_id
                    for item in findings
                ):
                    findings.append(_normalize_finding({
                        "source": "rule",
                        "code": "MCP_TOOL_ERROR",
                        "severity": "blocking",
                        "message": f"银行函证工具调用失败：{bank_result['error']}",
                        "evidence_ref": "mcp:bank_mock",
                        "procedure_id": bank_procedure_id,
                        "retryable": True,
                    }, procedure_id=bank_procedure_id))
            else:
                accounts = bank_result.get("accounts", [])
                tb_total = _as_float((bank_result.get("trial_balance") or {}).get("totals", {}).get("bank_deposits"))
                book_total = round(sum(_as_float(account.get("book_balance")) for account in accounts), 2)
                if abs(tb_total - book_total) > 0.01:
                    findings.append(_normalize_finding({
                        "source": "rule",
                        "code": "CROSS_FOOT_TB_BANK",
                        "severity": "blocking",
                        "message": f"试算平衡表银行存款合计 {tb_total:,.2f} 与银行账户账面合计 {book_total:,.2f} 不一致",
                        "evidence_ref": "mcp:erp_excel:read_trial_balance",
                        "procedure_id": bank_procedure_id,
                        "retryable": False,
                    }, procedure_id=bank_procedure_id))
                tb_ids = {item["account_id"] for item in (bank_result.get("trial_balance") or {}).get("bank_accounts", [])}
                account_ids = {account["account_id"] for account in accounts}
                missing = sorted(tb_ids - account_ids)
                if missing:
                    findings.append(_normalize_finding({
                        "source": "rule",
                        "code": "CROSS_FOOT_ACCOUNT_COVERAGE",
                        "severity": "blocking",
                        "message": f"银行函证未覆盖账户：{', '.join(missing)}",
                        "evidence_ref": "mcp:erp_excel:read_trial_balance",
                        "procedure_id": bank_procedure_id,
                        "retryable": False,
                    }, procedure_id=bank_procedure_id))
                journal_rows = (bank_result.get("journal") or {}).get("rows", [])
                journal_balance: dict[str, float] = {}
                for row in journal_rows:
                    if isinstance(row, list) and len(row) >= 6:
                        journal_balance[str(row[1])] = _as_float(row[5])
                for account in accounts:
                    bank_code = account.get("bank_code")
                    statement = (bank_result.get("statements") or {}).get(bank_code, {})
                    rows = statement.get("rows", [])
                    if not rows or account["account_id"] not in journal_balance:
                        continue
                    statement_balance = _as_float(rows[-1][4] if isinstance(rows[-1], list) else None)
                    journal_bal = journal_balance[account["account_id"]]
                    if abs(statement_balance - journal_bal) > 0.01:
                        findings.append(_normalize_finding({
                            "source": "rule",
                            "code": f"CROSS_FOOT_JOURNAL_{str(bank_code).upper()}",
                            "severity": "warning",
                            "message": (
                                f"{account['bank_name']} 对账单期末余额 {statement_balance:,.2f} "
                                f"与银行存款日记账余额 {journal_bal:,.2f} 不一致"
                            ),
                            "evidence_ref": f"mcp:erp_excel:{bank_code}",
                            "procedure_id": bank_procedure_id,
                            "retryable": False,
                        }, procedure_id=bank_procedure_id))
            self._event(task, "agent", "cross_foot.completed", {"findings": len(findings)})
            output_ref = self._snapshot(task, "cross_foot", findings)
            self._end_run(run_id, started, "succeeded", output_ref=output_ref)
            return {"findings": findings}
        except Exception as exc:
            self._end_run(run_id, started, "failed", error=str(exc))
            raise

    def review_simple(self, state: AuditState) -> dict[str, Any]:
        task = self._task(state["task_id"])
        run_id, started = self._start_run(task, "review_simple", "review", "rules")
        try:
            findings = list(state.get("findings") or [])
            findings.extend(self._review_simple(state))
            findings = [_normalize_finding(item) for item in findings]
            blocking = [item for item in findings if item["severity"] == "blocking"]
            decision = "fail" if blocking else "pass"
            retry_count = int(state.get("retry_count", 0))
            will_retry = decision == "fail" and retry_count < 2
            needs_human = decision == "fail" and retry_count >= 2
            review = {
                "decision": decision,
                "reviewer": "rule_engine",
                "findings_count": len(findings),
                "blocking_count": len(blocking),
                "retry_count": retry_count,
                "will_retry": will_retry,
                "needs_human": needs_human,
                "pending": [item["message"] for item in findings if item["severity"] != "info"],
            }
            self._write_findings(task, findings)
            self._write_review_decision(task, review, "task")
            status = "awaiting_human" if needs_human else ("retry_pending" if will_retry else "reviewing")
            self._set_task(task["id"], review_json=review, status=status)
            self._event(task, "agent", "review.completed", {
                "decision": decision,
                "findings_count": len(findings),
                "blocking_count": len(blocking),
                "retry_count": retry_count,
            })
            self._event(task, "agent", f"review.{decision}ed" if decision == "fail" else "review.passed", {
                "decision": decision,
                "blocking_count": len(blocking),
            })
            output_ref = self._snapshot(task, "review_simple", review)
            self._end_run(run_id, started, "succeeded", output_ref=output_ref)
            return {
                "findings": findings,
                "review": review,
                "will_retry": will_retry,
                "needs_human": needs_human,
            }
        except Exception as exc:
            self._end_run(run_id, started, "failed", error=str(exc))
            raise

    def _review_simple(self, state: AuditState) -> list[dict[str, Any]]:
        findings: list[dict[str, Any]] = []
        if state.get("no_evidence") or not state.get("citations"):
            findings.append({
                "source": "rule",
                "code": "NO_STANDARDS_EVIDENCE",
                "severity": "warning",
                "message": "准则库中未找到可解析依据，未生成带引用的审计结论。",
                "evidence_ref": "standards:retrieval",
            })
        return findings

    def _citation_findings(self, task: dict[str, Any]) -> list[dict[str, Any]]:
        findings: list[dict[str, Any]] = []
        for procedure in self._procedures(task["id"]):
            if procedure["status"] == "passed" and not self._procedure_has_citations(task["id"], procedure["id"]):
                findings.append({
                    "source": "rule",
                    "code": "CITATION_MISSING",
                    "severity": "blocking",
                    "message": f"程序 {procedure['id']} 缺少可解析的准则引用，不能进入人工确认。",
                    "evidence_ref": "standards:retrieval",
                    "procedure_id": procedure["id"],
                    "retryable": False,
                })
        return findings

    def review_task(self, state: AuditState) -> dict[str, Any]:
        task = self._task(state["task_id"])
        run_id, started = self._start_run(task, "review_task", "review", "rules")
        try:
            findings = [_normalize_finding(item) for item in (state.get("findings") or [])]
            findings.extend(self._citation_findings(task))
            normalized = []
            seen: set[tuple[str, str, str | None, str | None]] = set()
            for finding in findings:
                key = (finding["code"], finding["message"], finding.get("evidence_ref"), finding.get("procedure_id"))
                if key in seen:
                    continue
                seen.add(key)
                normalized.append(finding)
            findings = normalized
            blocking = [item for item in findings if item["severity"] == "blocking"]
            retryable = [item for item in blocking if item.get("retryable")]
            nonretryable = [item for item in blocking if not item.get("retryable")]
            retry_targets: list[str] = []
            for finding in retryable:
                procedure_id = finding.get("procedure_id")
                if procedure_id and procedure_id not in retry_targets:
                    retry_targets.append(procedure_id)
            if retryable and not retry_targets:
                retry_targets = [
                    procedure["id"] for procedure in self._procedures(task["id"])
                    if procedure["status"] != "passed"
                ]
            counts = state.get("procedure_retry_counts") or {}
            will_retry = (
                bool(retryable)
                and not nonretryable
                and bool(retry_targets)
                and all(int(counts.get(procedure_id, 0)) < 2 for procedure_id in retry_targets)
            )
            decision = "fail" if blocking else "pass"
            needs_human = decision == "fail" and not will_retry
            retry_count = int(state.get("retry_count", 0))
            review = {
                "decision": decision,
                "scope": "task",
                "reviewer": "rule_engine",
                "findings_count": len(findings),
                "blocking_count": len(blocking),
                "retry_count": retry_count,
                "will_retry": will_retry,
                "needs_human": needs_human,
                "retry_targets": retry_targets if will_retry else [],
                "pending": [item["message"] for item in findings if item["severity"] != "info"],
            }
            self._write_findings(task, findings)
            self._write_review_decision(task, review, "task")
            status = "awaiting_human" if needs_human else ("retry_pending" if will_retry else "reviewing")
            self._set_task(task["id"], review_json=review, status=status)
            citations = self._citations_for_task(task["id"])
            self._event(task, "agent", "review.completed", {
                "decision": decision,
                "findings_count": len(findings),
                "blocking_count": len(blocking),
                "retry_count": retry_count,
            })
            self._event(task, "agent", "review.passed" if decision == "pass" else "review.failed", {
                "decision": decision,
                "blocking_count": len(blocking),
            })
            output_ref = self._snapshot(task, "review_task", review)
            self._end_run(run_id, started, "succeeded", output_ref=output_ref)
            return {
                "findings": findings,
                "review": review,
                "will_retry": will_retry,
                "needs_human": needs_human,
                "retry_targets": retry_targets if will_retry else [],
                "citations": citations,
            }
        except Exception as exc:
            self._end_run(run_id, started, "failed", error=str(exc))
            raise

    def retry(self, state: AuditState) -> dict[str, Any]:
        task = self._task(state["task_id"])
        retry_count = int(state.get("retry_count", 0)) + 1
        run_id, started = self._start_run(task, "retry", "system", "none")
        try:
            if state.get("task_type") == "complex":
                targets = [
                    procedure_id for procedure_id in (state.get("retry_targets") or [])
                    if self._procedure(task["id"], procedure_id)
                ]
                if not targets and state.get("active_procedure_id"):
                    targets = [state["active_procedure_id"]]
                counts = dict(state.get("procedure_retry_counts") or {})
                for procedure_id in targets:
                    counts[procedure_id] = int(counts.get(procedure_id, 0)) + 1
                    self._set_procedure_status(procedure_id, "retry_pending")
                findings = [
                    finding for finding in (state.get("findings") or [])
                    if finding.get("procedure_id") not in targets
                ]
                target_procedure = self._procedure(task["id"], targets[0]) if targets else None
                index = int(target_procedure["order_index"]) if target_procedure else int(state.get("procedure_index", 0))
                self._set_task(task["id"], auto_retry_count=retry_count, status="retry_pending")
                self._event(task, "system", "retry.triggered", {
                    "retry_count": retry_count,
                    "max_retries": 2,
                    "procedure_retry_targets": targets,
                    "procedure_retry_counts": counts,
                    "findings": [
                        item["code"] for item in state.get("findings", [])
                        if item["severity"] == "blocking"
                    ],
                })
                self._end_run(run_id, started, "succeeded")
                return {
                    "retry_count": retry_count,
                    "findings": findings,
                    "review": {},
                    "procedure_review": {},
                    "procedure_decision": "",
                    "will_retry": False,
                    "needs_human": False,
                    "procedure_retry_counts": counts,
                    "retry_targets": targets,
                    "active_procedure_id": targets[0] if targets else state.get("active_procedure_id"),
                    "procedure_index": index,
                }

            self._set_task(task["id"], auto_retry_count=retry_count, status="retry_pending")
            self._event(task, "system", "retry.triggered", {
                "retry_count": retry_count,
                "max_retries": 2,
                "findings": [item["code"] for item in state.get("findings", []) if item["severity"] == "blocking"],
            })
            self._end_run(run_id, started, "succeeded")
            return {
                "retry_count": retry_count,
                "findings": [],
                "review": {},
                "will_retry": False,
                "needs_human": False,
            }
        except Exception as exc:
            self._end_run(run_id, started, "failed", error=str(exc))
            raise

    def human_gate(self, state: AuditState) -> dict[str, Any]:
        task = self._task(state["task_id"])
        human_rerun_count = int(task.get("human_rerun_count") or 0)
        already_required = any(
            event["event_type"] == "human.required"
            and event.get("payload", {}).get("human_rerun_count") == human_rerun_count
            for event in self.db.list_events(task["id"])
        )
        if not already_required:
            self._event(task, "system", "human.required", {
                "reason": "自动重试已达上限或存在不可重试阻断",
                "review": state.get("review"),
                "findings": state.get("findings"),
                "procedure_retry_counts": state.get("procedure_retry_counts"),
                "human_rerun_count": human_rerun_count,
            })
        self._set_task(task["id"], status="awaiting_human")
        decision = interrupt({
            "type": "human_escalation",
            "task_id": task["id"],
            "review": state.get("review"),
            "findings": state.get("findings"),
            "procedure_retry_counts": state.get("procedure_retry_counts"),
            "message": "自动重试已达上限或存在不可重试阻断，请人工处理差异后重跑，或确认待补事项。",
        })
        if not isinstance(decision, dict):
            decision = {"action": "cancel"}
        action = decision.get("action")
        if action == "rerun":
            human_rerun_count = int(task.get("human_rerun_count", 0)) + 1
            if state.get("task_type") == "complex":
                targets: list[str] = []
                for finding in state.get("findings") or []:
                    if finding.get("severity") == "blocking" and finding.get("retryable"):
                        procedure_id = finding.get("procedure_id")
                        if procedure_id and procedure_id not in targets:
                            targets.append(procedure_id)
                if not targets:
                    targets = [
                        procedure["id"] for procedure in self._procedures(task["id"])
                        if procedure["status"] != "passed"
                    ]
                if not targets and state.get("active_procedure_id"):
                    targets = [state["active_procedure_id"]]
                counts = dict(state.get("procedure_retry_counts") or {})
                for procedure_id in targets:
                    counts[procedure_id] = 0
                    self._set_procedure_status(procedure_id, "retry_pending")
                target_procedure = self._procedure(task["id"], targets[0]) if targets else None
                index = int(target_procedure["order_index"]) if target_procedure else int(state.get("procedure_index", 0))
                findings = [
                    finding for finding in (state.get("findings") or [])
                    if finding.get("procedure_id") not in targets
                ]
                self._set_task(task["id"], human_rerun_count=human_rerun_count, auto_retry_count=0, status="running")
                self._event(task, "human", "human.rerun", {
                    "note": decision.get("note"),
                    "human_rerun_count": human_rerun_count,
                    "procedure_retry_targets": targets,
                })
                return {
                    "human_action": "rerun",
                    "human_note": decision.get("note"),
                    "retry_count": 0,
                    "findings": findings,
                    "review": {},
                    "procedure_review": {},
                    "procedure_decision": "",
                    "needs_human": False,
                    "will_retry": False,
                    "procedure_retry_counts": counts,
                    "retry_targets": targets,
                    "active_procedure_id": targets[0] if targets else state.get("active_procedure_id"),
                    "procedure_index": index,
                }

            self._set_task(task["id"], human_rerun_count=human_rerun_count, auto_retry_count=0, status="running")
            self._event(task, "human", "human.rerun", {"note": decision.get("note"), "human_rerun_count": human_rerun_count})
            return {
                "human_action": "rerun",
                "human_note": decision.get("note"),
                "retry_count": 0,
                "findings": [],
                "review": {},
                "needs_human": False,
            }
        if action == "resolve":
            note = decision.get("note") or ""
            self._set_task(task["id"], status="prompt_sheet_draft")
            self._event(task, "human", "human.resolved", {"note": note})
            return {"human_action": "resolve", "human_note": note}
        self._set_task(task["id"], status="cancelled", completed_at=utcnow())
        self._event(task, "human", "human.cancelled", {"note": decision.get("note")})
        return {"human_action": "cancel"}

    def summarize(self, state: AuditState) -> dict[str, Any]:
        task = self._task(state["task_id"])
        engagement = self._engagement(task)
        run_id, started = self._start_run(task, "summarize", "summary", "none")
        try:
            review = state.get("review") or {}
            needs_human = bool(review.get("decision") == "fail" or state.get("needs_human"))
            citations = state.get("citations") or []
            if state.get("task_type") == "complex":
                combined = self._citations_for_task(task["id"])
                if combined:
                    citations = combined
            self._set_task(task["id"], status="prompt_sheet_draft")
            sheet = build_sheet(
                engagement=engagement,
                task=task,
                intent=state.get("intent") or {},
                citations=citations,
                review=review,
                findings=state.get("findings") or [],
                bank_result=state.get("bank_result") or {},
                no_evidence=bool(state.get("no_evidence")),
                needs_human=needs_human,
                human_note=str(state.get("human_note") or ""),
            )
            saved = save_sheet(self.db, self.settings.data_dir, task["engagement_id"], sheet)
            self._set_task(task["id"], status="awaiting_sheet_confirmation")
            self._event(task, "agent", "sheet.created", {
                "sheet_id": saved["id"],
                "version": saved["version"],
                "status": saved["status"],
                "needs_human": needs_human,
            })
            output_ref = self._snapshot(task, "sheet", saved)
            self._end_run(run_id, started, "succeeded", output_ref=output_ref)
            return {"sheet_id": saved["id"]}
        except Exception as exc:
            self._set_task(task["id"], status="failed", error=str(exc), completed_at=utcnow())
            self._event(task, "system", "task.failed", {"node": "summarize", "error": str(exc)})
            self._end_run(run_id, started, "failed", error=str(exc))
            raise
