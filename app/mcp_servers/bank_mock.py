from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from mcp.server.fastmcp import FastMCP

from app.mcp_servers.common import engagement_dir, err, load_state, ok, reset_state, save_state, take_tool_error


mcp = FastMCP("bank_mock")


def _account(state: dict[str, Any], account_id: str) -> dict[str, Any] | None:
    return next((account for account in state["accounts"] if account["account_id"] == account_id), None)


def _response(state: dict[str, Any], account_id: str, attempt: int) -> dict[str, Any]:
    response = dict(state["responses"].get(account_id, {}))
    if account_id == "ba_002":
        persistent = state.get("flags", {}).get("force_persistent_difference", False)
        if not persistent and attempt >= 1:
            response["difference_reason"] = response.get("explained_reason")
            response["evidence"] = ["doc:bank_statement_ccb", "doc:journal_2025"]
            response["adjustment"] = "建议补记财务费用 50,000.00，并调整银行存款账面余额"
        else:
            response["difference_reason"] = None
            response["evidence"] = ["mcp:bank_mock:resp_002"]
    if account_id == "ba_003":
        response.setdefault("alternative_procedures", ["核对招行对账单", "取得账户注销证明"])
    return response


@mcp.tool()
def list_accounts(engagement_id: str) -> dict[str, Any]:
    """List bank accounts and book balances for an engagement."""
    state = load_state()
    if take_tool_error(state):
        return err("BANK_TIMEOUT", "mock bank did not respond", retryable=True)
    state["tool_calls"]["list_accounts"] = state["tool_calls"].get("list_accounts", 0) + 1
    save_state(state)
    return ok(engagement_id=engagement_id, accounts=state["accounts"], attempt=state.get("attempt", 0))


@mcp.tool()
def send_confirmation(engagement_id: str, account_id: str) -> dict[str, Any]:
    """Generate and send a mock bank confirmation letter."""
    state = load_state()
    if take_tool_error(state):
        return err("BANK_TIMEOUT", "mock bank did not respond", retryable=True)
    account = _account(state, account_id)
    if account is None:
        return err("ACCOUNT_NOT_FOUND", f"unknown account {account_id}", retryable=False)
    confirmation_id = f"conf_{engagement_id}_{account_id}"
    letter_dir = engagement_dir(engagement_id) / "mock" / "letters"
    letter_dir.mkdir(parents=True, exist_ok=True)
    letter_path = letter_dir / f"{account_id}.txt"
    letter_path.write_text(
        "\n".join([
            "银行询证函（mock）",
            f"被审计单位：华信精密制造有限公司（虚构）",
            f"银行：{account['bank_name']}",
            f"账号：{account['account_no']}",
            f"账面余额：{account['book_balance']:.2f}",
            "请直接回函至会计师事务所。",
        ]),
        encoding="utf-8",
    )
    state["confirmations"][account_id] = {
        "confirmation_id": confirmation_id,
        "letter_path": str(letter_path),
        "sent_at": datetime.now(timezone.utc).isoformat(),
    }
    state["tool_calls"]["send_confirmation"] = state["tool_calls"].get("send_confirmation", 0) + 1
    save_state(state)
    return ok(confirmation_id=confirmation_id, letter_path=str(letter_path), account_id=account_id)


@mcp.tool()
def get_response(engagement_id: str, account_id: str, attempt: int = 0) -> dict[str, Any]:
    """Return the mock bank response for a confirmation."""
    state = load_state()
    if take_tool_error(state):
        return err("BANK_TIMEOUT", "mock bank did not respond", retryable=True)
    account = _account(state, account_id)
    if account is None:
        return err("ACCOUNT_NOT_FOUND", f"unknown account {account_id}", retryable=False)
    state["attempt"] = max(state.get("attempt", 0), attempt)
    state["tool_calls"]["get_response"] = state["tool_calls"].get("get_response", 0) + 1
    save_state(state)
    response = _response(state, account_id, attempt)
    return ok(account_id=account_id, account=account, response=response, attempt=attempt)


@mcp.tool()
def reset(force_persistent_difference: bool = False, force_tool_error: bool = False) -> dict[str, Any]:
    """Reset mock bank state and return it."""
    state = reset_state(force_persistent_difference=force_persistent_difference, force_tool_error=force_tool_error)
    return ok(flags=state["flags"], accounts=state["accounts"])


if __name__ == "__main__":
    mcp.run()
