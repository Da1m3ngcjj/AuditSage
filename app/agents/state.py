from __future__ import annotations

from typing import Any, TypedDict


class AuditState(TypedDict, total=False):
    task_id: str
    engagement_id: str
    message: str
    task_type: str
    intent: dict[str, Any]
    plan: dict[str, Any]
    plan_confirmed: bool
    citations: list[dict[str, Any]]
    no_evidence: bool
    bank_result: dict[str, Any]
    findings: list[dict[str, Any]]
    review: dict[str, Any]
    retry_count: int
    will_retry: bool
    needs_human: bool
    human_action: str
    human_note: str
    cancelled: bool
    sheet_id: str
    error: str
    active_procedure_id: str
    procedure_index: int
    procedure_results: dict[str, dict[str, Any]]
    procedure_citations: dict[str, list[dict[str, Any]]]
    procedure_retry_counts: dict[str, int]
    retry_targets: list[str]
    workpapers: list[dict[str, Any]]
    procedure_review: dict[str, Any]
    procedure_decision: str
    procedures_done: bool
    dispatch_error: str
