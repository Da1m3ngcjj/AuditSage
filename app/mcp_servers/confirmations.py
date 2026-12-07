from __future__ import annotations

import json
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from mcp.server.fastmcp import FastMCP

from app.mcp_servers.common import DATA_DIR, engagement_dir, err, ok
from app.services import datasets


mcp = FastMCP("confirmations")

STATE_PATH = DATA_DIR / "mock" / "confirmations_state.json"
FIXTURE_PATH = DATA_DIR / "fixtures" / "confirmations.json"
SCENARIOS = ("clean", "differences", "no_response", "tool_error", "persistent_difference")
DEFAULT_SCENARIO = "differences"
KIND_ALIASES = {"ar": "应收", "ap": "应付", "应收": "应收", "应付": "应付"}
RESPONSE_DATE = "2026-02-10"

PARTIAL_OVERRIDES: dict[str, dict[str, dict[str, Any]]] = {
    "differences": {
        "AP-001": {
            "confirmed_ratio": 0.8,
            "difference_reason_template": "供应商确认 {confirmed:,.2f}，其余 {rest:,.2f} 已于期后支付，回函未包含",
            "evidence_refs": ["doc:subsequent_payments:AP-INV-2025-001"],
            "note": "部分回函",
        }
    }
}


def _fixture_responses() -> dict[str, Any]:
    if not FIXTURE_PATH.exists():
        return {}
    try:
        payload = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    responses = payload.get("responses")
    return responses if isinstance(responses, dict) else {}


def _save_state(state: dict[str, Any]) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def _reset_state(engagement_id: str | None, scenario: str) -> dict[str, Any]:
    state = {
        "engagement_id": engagement_id,
        "scenario": scenario,
        "responses": _fixture_responses(),
        "confirmations": {},
        "tool_calls": {},
        "tool_error_used": False,
    }
    _save_state(state)
    return state


def _load_state() -> dict[str, Any]:
    if not STATE_PATH.exists():
        return _reset_state(None, DEFAULT_SCENARIO)
    try:
        state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _reset_state(None, DEFAULT_SCENARIO)
    state.setdefault("scenario", DEFAULT_SCENARIO)
    state.setdefault("confirmations", {})
    state.setdefault("tool_calls", {})
    state.setdefault("responses", _fixture_responses())
    return state


def _take_tool_error(state: dict[str, Any]) -> bool:
    if state.get("scenario") != "tool_error" or state.get("tool_error_used"):
        return False
    state["tool_error_used"] = True
    _save_state(state)
    return True


def _normalize_kind(kind: str) -> str | None:
    text = str(kind or "").strip()
    return KIND_ALIASES.get(text.lower()) or KIND_ALIASES.get(text)


def _confirmation_rows(engagement_id: str, kind: str | None = None) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    result = datasets.load_dataset(engagement_dir(engagement_id) / "documents", "confirmation_list")
    payload = result.to_dict()
    if not result.ok:
        first = result.errors[0]
        return None, err(first.code, first.message, retryable=False) | {"validation": payload}
    rows = payload["rows"]
    if kind is not None:
        rows = [row for row in rows if row.get("kind") == kind]
    total = sum((Decimal(str(row.get("book_balance") or "0")) for row in rows), Decimal("0"))
    return {
        "rows": rows,
        "totals": {"book_balance": format(total, "f")},
        "warnings": payload["warnings"],
        "path": payload["path"],
    }, None


def _matched(book: float) -> dict[str, Any]:
    return {
        "status": "matched",
        "confirmed_balance": book,
        "difference": 0.0,
        "difference_reason": None,
        "evidence_refs": [],
        "alternative_procedures": [],
        "note": "余额一致",
    }


def _no_response() -> dict[str, Any]:
    return {
        "status": "no_response",
        "confirmed_balance": None,
        "difference": None,
        "difference_reason": None,
        "evidence_refs": [],
        "alternative_procedures": [],
        "note": "未收到回函",
    }


def _response_for(state: dict[str, Any], record: dict[str, Any], attempt: int) -> dict[str, Any]:
    scenario = state.get("scenario") or DEFAULT_SCENARIO
    item_id = record["item_id"]
    book = float(record.get("book_balance") or 0.0)
    if scenario == "clean":
        response = _matched(book)
    elif scenario == "no_response":
        response = _no_response()
    else:
        base = state.get("responses", {}).get(item_id)
        response = dict(base) if isinstance(base, dict) else _matched(book)
        override = PARTIAL_OVERRIDES.get(scenario, {}).get(item_id)
        if override is not None:
            confirmed = round(book * float(override["confirmed_ratio"]), 2)
            difference = round(confirmed - book, 2)
            response = {
                "status": "partial",
                "confirmed_balance": confirmed,
                "difference": difference,
                "difference_reason": override["difference_reason_template"].format(
                    confirmed=confirmed, rest=-difference
                ),
                "evidence_refs": list(override.get("evidence_refs") or []),
                "alternative_procedures": [],
                "note": override.get("note") or "部分回函",
            }
        elif scenario == "persistent_difference" and response.get("status") in {"difference", "partial"}:
            response = dict(response)
            response["difference_reason"] = None
            response["evidence_refs"] = []
    return {
        "confirmation_id": record["confirmation_id"],
        "item_id": item_id,
        "kind": record.get("kind"),
        "status": response.get("status"),
        "confirmed_balance": response.get("confirmed_balance"),
        "difference": response.get("difference"),
        "difference_reason": response.get("difference_reason"),
        "evidence_refs": response.get("evidence_refs") or [],
        "alternative_procedures": response.get("alternative_procedures") or [],
        "note": response.get("note"),
        "attempt": attempt,
        "response_date": None if response.get("status") == "no_response" else RESPONSE_DATE,
    }


@mcp.tool()
def list_items(engagement_id: str, kind: str) -> dict[str, Any]:
    """List AR/AP confirmation items and book balances for an engagement."""
    state = _load_state()
    if _take_tool_error(state):
        return err("CONFIRM_TIMEOUT", "mock confirmation service did not respond", retryable=True)
    normalized = _normalize_kind(kind)
    if normalized is None:
        return err("BAD_KIND", f"unknown confirmation kind {kind}", retryable=False)
    data, failure = _confirmation_rows(engagement_id, normalized)
    if failure is not None:
        return failure
    state["tool_calls"]["list_items"] = state["tool_calls"].get("list_items", 0) + 1
    _save_state(state)
    return ok(
        engagement_id=engagement_id,
        kind=normalized,
        items=data["rows"],
        totals=data["totals"],
        warnings=data["warnings"],
    )


@mcp.tool()
def send(engagement_id: str, item_ids: list[str], procedure_id: str) -> dict[str, Any]:
    """Generate and send mock AR/AP confirmation letters."""
    state = _load_state()
    if _take_tool_error(state):
        return err("CONFIRM_TIMEOUT", "mock confirmation service did not respond", retryable=True)
    if not item_ids:
        return err("NO_ITEMS", "item_ids 不能为空", retryable=False)
    data, failure = _confirmation_rows(engagement_id)
    if failure is not None:
        return failure
    by_id = {row["item_id"]: row for row in data["rows"]}
    unknown = [item_id for item_id in item_ids if item_id not in by_id]
    if unknown:
        return err("ITEM_NOT_FOUND", f"函证清单中没有项目：{', '.join(unknown)}", retryable=False)
    letter_dir = engagement_dir(engagement_id) / "mock" / "confirmations"
    letter_dir.mkdir(parents=True, exist_ok=True)
    sent_at = datetime.now(timezone.utc).isoformat()
    confirmations = []
    for item_id in item_ids:
        row = by_id[item_id]
        confirmation_id = f"CONF-{procedure_id}-{item_id}"
        letter_path = letter_dir / f"{procedure_id}_{item_id}.txt"
        letter_path.write_text(
            "\n".join([
                "往来询证函（mock）",
                "被审计单位：华信精密制造有限公司（虚构）",
                f"类型：{row.get('kind')}",
                f"对方名称：{row.get('counterparty_name')}",
                f"联系人：{row.get('contact_name') or '财务负责人'}",
                f"账面余额：{row.get('book_balance')}",
                "请直接回函至会计师事务所。",
            ]),
            encoding="utf-8",
        )
        record = {
            "confirmation_id": confirmation_id,
            "item_id": item_id,
            "kind": row.get("kind"),
            "counterparty_id": row.get("counterparty_id"),
            "counterparty_name": row.get("counterparty_name"),
            "contact_name": row.get("contact_name"),
            "contact_address": row.get("contact_address"),
            "book_balance": row.get("book_balance"),
            "selected": row.get("selected"),
            "sent_at": sent_at,
            "letter_path": str(letter_path),
        }
        state["confirmations"][confirmation_id] = record
        confirmations.append(record)
    state["tool_calls"]["send"] = state["tool_calls"].get("send", 0) + 1
    _save_state(state)
    return ok(
        confirmations=confirmations,
        confirmation_ids=[record["confirmation_id"] for record in confirmations],
        sent_at=sent_at,
    )


@mcp.tool()
def get_responses(engagement_id: str, confirmation_ids: list[str], attempt: int = 0) -> dict[str, Any]:
    """Return mock confirmation responses for previously sent letters."""
    state = _load_state()
    if _take_tool_error(state):
        return err("CONFIRM_TIMEOUT", "mock confirmation service did not respond", retryable=True)
    if not confirmation_ids:
        return err("NO_CONFIRMATIONS", "confirmation_ids 不能为空", retryable=False)
    missing = [confirmation_id for confirmation_id in confirmation_ids if confirmation_id not in state["confirmations"]]
    if missing:
        return err("CONFIRMATION_NOT_FOUND", f"尚未发送的函证：{', '.join(missing)}", retryable=False)
    state["attempt"] = max(int(state.get("attempt") or 0), int(attempt))
    state["tool_calls"]["get_responses"] = state["tool_calls"].get("get_responses", 0) + 1
    responses = [
        _response_for(state, state["confirmations"][confirmation_id], int(attempt))
        for confirmation_id in confirmation_ids
    ]
    _save_state(state)
    return ok(
        engagement_id=engagement_id,
        attempt=int(attempt),
        scenario=state.get("scenario"),
        responses=responses,
    )


@mcp.tool()
def reset(engagement_id: str, scenario: str = DEFAULT_SCENARIO) -> dict[str, Any]:
    """Reset mock confirmation state to a reproducible scenario."""
    name = str(scenario or DEFAULT_SCENARIO).strip().lower()
    if name not in SCENARIOS:
        return err("BAD_SCENARIO", f"未知场景 {scenario}；支持：{', '.join(SCENARIOS)}", retryable=False)
    _reset_state(engagement_id, name)
    return ok(engagement_id=engagement_id, scenario=name)


if __name__ == "__main__":
    mcp.run()
