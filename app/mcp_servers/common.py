from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


DATA_DIR = Path(os.getenv("AUDITSAGE_DATA_DIR", str(Path(__file__).resolve().parents[2] / "data"))).resolve()
STATE_PATH = DATA_DIR / "mock" / "bank_state.json"
FIXTURE_PATH = DATA_DIR / "fixtures" / "bank_mock.json"


def ok(**payload: Any) -> dict[str, Any]:
    return {"ok": True, **payload}


def err(code: str, message: str, retryable: bool = False) -> dict[str, Any]:
    return {"ok": False, "error": {"code": code, "message": message, "retryable": retryable}}


def load_state() -> dict[str, Any]:
    if not STATE_PATH.exists():
        reset_state()
    return json.loads(STATE_PATH.read_text(encoding="utf-8"))


def save_state(state: dict[str, Any]) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def reset_state(force_persistent_difference: bool = False, force_tool_error: bool = False) -> dict[str, Any]:
    fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    state = {
        "fixture": str(FIXTURE_PATH),
        "flags": {
            "force_persistent_difference": bool(force_persistent_difference),
            "force_tool_error": bool(force_tool_error),
        },
        "attempt": 0,
        "tool_calls": {},
        "tool_error_used": False,
        "accounts": fixture["accounts"],
        "responses": fixture["responses"],
        "confirmations": {},
    }
    save_state(state)
    return state


def take_tool_error(state: dict[str, Any]) -> bool:
    if state.get("flags", {}).get("force_tool_error") and not state.get("tool_error_used"):
        state["tool_error_used"] = True
        save_state(state)
        return True
    return False


def engagement_dir(engagement_id: str) -> Path:
    return DATA_DIR / "engagements" / engagement_id


def find_document(engagement_id: str, *keywords: str) -> Path | None:
    directory = engagement_dir(engagement_id) / "documents"
    if not directory.exists():
        return None
    files = sorted(directory.glob("*"), key=lambda item: item.stat().st_mtime)
    for path in files:
        if all(keyword in path.name for keyword in keywords):
            return path
    return None
