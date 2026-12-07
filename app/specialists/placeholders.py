from __future__ import annotations

from typing import Any

from app.specialists.base import SpecialistContext, SpecialistResult


class PendingSpecialist:
    def __init__(self, name: str, area: str):
        self.name = name
        self.area = area
        self.retrieval_hint = ""

    def plan(self, intent: dict[str, Any], engagement: dict[str, Any]) -> list[dict[str, Any]]:
        return []

    def execute(self, ctx: SpecialistContext) -> SpecialistResult:
        message = f"{self.area}专员尚未实现（{self.name}）"
        return SpecialistResult(
            status="failed",
            summary=message,
            findings=[{
                "source": "rule",
                "code": "SPECIALIST_NOT_IMPLEMENTED",
                "severity": "blocking",
                "message": message,
                "evidence_ref": f"specialist:{self.name}",
                "procedure_id": ctx.procedure.get("id"),
                "workpaper_id": None,
                "amount": None,
                "retryable": False,
            }],
            result_json={"implemented": False},
        )

    def review(self, ctx: SpecialistContext, result: SpecialistResult) -> list[dict[str, Any]]:
        return list(result.findings)
