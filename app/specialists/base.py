from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Protocol


def jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(item) for item in value]
    return value


@dataclass
class SpecialistContext:
    db: Any
    settings: Any
    task: dict[str, Any]
    engagement: dict[str, Any]
    procedure: dict[str, Any]
    attempt: int
    citations: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class SpecialistResult:
    status: str
    summary: str
    workpaper_sections: list[dict[str, Any]] = field(default_factory=list)
    findings: list[dict[str, Any]] = field(default_factory=list)
    evidence: list[dict[str, Any]] = field(default_factory=list)
    samples: list[dict[str, Any]] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    result_json: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "summary": self.summary,
            "workpaper_sections": jsonable(self.workpaper_sections),
            "findings": jsonable(self.findings),
            "evidence": jsonable(self.evidence),
            "samples": jsonable(self.samples),
            "metrics": jsonable(self.metrics),
            "result_json": jsonable(self.result_json),
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "SpecialistResult":
        return cls(
            status=str(payload.get("status") or "failed"),
            summary=str(payload.get("summary") or ""),
            workpaper_sections=list(payload.get("workpaper_sections") or []),
            findings=list(payload.get("findings") or []),
            evidence=list(payload.get("evidence") or []),
            samples=list(payload.get("samples") or []),
            metrics=dict(payload.get("metrics") or {}),
            result_json=dict(payload.get("result_json") or {}),
        )


class Specialist(Protocol):
    name: str
    area: str

    def plan(self, intent: dict[str, Any], engagement: dict[str, Any]) -> list[dict[str, Any]]: ...

    def execute(self, ctx: SpecialistContext) -> SpecialistResult: ...

    def review(self, ctx: SpecialistContext, result: SpecialistResult) -> list[dict[str, Any]]: ...
