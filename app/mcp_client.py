from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from app.config import BASE_DIR, settings


class MCPError(RuntimeError):
    pass


def _envelope(code: str, message: str, retryable: bool) -> dict[str, Any]:
    return {"ok": False, "error": {"code": code, "message": message, "retryable": retryable}}


def _server_params(module: str, data_dir: Path | None = None) -> StdioServerParameters:
    env = os.environ.copy()
    env["AUDITSAGE_DATA_DIR"] = str((data_dir or settings.data_dir).resolve())
    env["PYTHONPATH"] = str(BASE_DIR) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", module],
        env=env,
        cwd=str(BASE_DIR),
    )


@asynccontextmanager
async def _session(module: str, data_dir: Path | None = None) -> AsyncIterator[ClientSession]:
    async with stdio_client(_server_params(module, data_dir)) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            yield session


def _payload(result: Any) -> dict[str, Any]:
    structured = getattr(result, "structuredContent", None)
    if structured:
        return structured
    texts = []
    for item in getattr(result, "content", []) or []:
        text = getattr(item, "text", None)
        if text:
            texts.append(text)
    if not texts:
        raise MCPError("MCP tool returned no content")
    raw = "\n".join(texts)
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise MCPError(f"MCP tool returned non-JSON content: {raw[:200]}") from exc
    if not isinstance(payload, dict):
        raise MCPError("MCP tool returned non-object JSON")
    return payload


async def _call(session: ClientSession, tool: str, arguments: dict[str, Any], attempts: int = 3) -> dict[str, Any]:
    last_error: Exception | None = None
    for _ in range(attempts):
        try:
            result = await session.call_tool(tool, arguments)
            if getattr(result, "isError", False):
                raise MCPError(f"MCP tool {tool} failed")
            payload = _payload(result)
            if payload.get("ok") is False:
                error = payload.get("error") or {}
                if error.get("retryable"):
                    last_error = MCPError(f"{error.get('code')}: {error.get('message')}")
                    continue
                raise MCPError(f"{error.get('code')}: {error.get('message')}")
            return payload
        except MCPError:
            raise
        except Exception as exc:
            last_error = exc
    raise MCPError(f"MCP tool {tool} failed after {attempts} attempts: {last_error}")


async def _call_once(session: ClientSession, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
    try:
        result = await session.call_tool(tool, arguments)
    except Exception as exc:
        return _envelope("MCP_CALL_FAILED", f"MCP 调用 {tool} 失败：{exc}", True)
    if getattr(result, "isError", False):
        return _envelope("MCP_TOOL_FAILED", f"MCP 工具 {tool} 返回错误", False)
    try:
        return _payload(result)
    except MCPError as exc:
        return _envelope("MCP_BAD_PAYLOAD", str(exc), False)


async def _list_tools(module: str, data_dir: Path | None = None) -> list[str]:
    async with _session(module, data_dir) as session:
        result = await session.list_tools()
        return [tool.name for tool in result.tools]


def list_mcp_tools(module: str, data_dir: Path | None = None) -> list[str]:
    return asyncio.run(_list_tools(module, data_dir))


async def call_mcp_tool_async(
    server: str,
    tool: str,
    arguments: dict[str, Any],
    data_dir: Path | None = None,
) -> dict[str, Any]:
    try:
        async with _session(f"app.mcp_servers.{server}", data_dir) as session:
            return await _call_once(session, tool, arguments)
    except Exception as exc:
        return _envelope("MCP_TRANSPORT_ERROR", str(exc), True)


def call_mcp_tool(
    server: str,
    tool: str,
    arguments: dict[str, Any],
    data_dir: Path | None = None,
) -> dict[str, Any]:
    return asyncio.run(call_mcp_tool_async(server, tool, arguments, data_dir))


async def reset_bank_mock_async(
    force_persistent_difference: bool = False,
    force_tool_error: bool = False,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    async with _session("app.mcp_servers.bank_mock", data_dir) as session:
        return await _call(session, "reset", {
            "force_persistent_difference": force_persistent_difference,
            "force_tool_error": force_tool_error,
        })


def reset_bank_mock(
    force_persistent_difference: bool = False,
    force_tool_error: bool = False,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    return asyncio.run(reset_bank_mock_async(force_persistent_difference, force_tool_error, data_dir))


async def collect_bank_confirmation_async(
    engagement_id: str,
    attempt: int,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    async with _session("app.mcp_servers.bank_mock", data_dir) as bank:
        accounts_payload = await _call(bank, "list_accounts", {"engagement_id": engagement_id})
        accounts = accounts_payload.get("accounts", [])
        confirmations = {}
        responses = {}
        for account in accounts:
            account_id = account["account_id"]
            send_payload = await _call(bank, "send_confirmation", {
                "engagement_id": engagement_id,
                "account_id": account_id,
            })
            response_payload = await _call(bank, "get_response", {
                "engagement_id": engagement_id,
                "account_id": account_id,
                "attempt": attempt,
            })
            confirmations[account_id] = send_payload
            responses[account_id] = response_payload
    async with _session("app.mcp_servers.erp_excel", data_dir) as erp:
        trial_balance = await _call(erp, "read_trial_balance", {"engagement_id": engagement_id})
        journal = await _call(erp, "read_journal", {"engagement_id": engagement_id})
        statements = {}
        for bank_code in ("icbc", "ccb", "cmb"):
            statements[bank_code] = await _call(erp, "read_bank_statement", {
                "engagement_id": engagement_id,
                "bank_code": bank_code,
            })
        contracts = await _call(erp, "read_contracts", {"engagement_id": engagement_id})
    return {
        "accounts": accounts,
        "confirmations": confirmations,
        "responses": responses,
        "trial_balance": trial_balance,
        "journal": journal,
        "statements": statements,
        "contracts": contracts,
        "attempt": attempt,
    }


def collect_bank_confirmation(engagement_id: str, attempt: int, data_dir: Path | None = None) -> dict[str, Any]:
    return asyncio.run(collect_bank_confirmation_async(engagement_id, attempt, data_dir))


async def reset_confirmations_async(
    engagement_id: str,
    scenario: str = "differences",
    data_dir: Path | None = None,
) -> dict[str, Any]:
    try:
        async with _session("app.mcp_servers.confirmations", data_dir) as session:
            payload = await _call_once(session, "reset", {
                "engagement_id": engagement_id,
                "scenario": scenario,
            })
    except BaseExceptionGroup as group:
        raise MCPError(str(group)) from group
    if payload.get("ok"):
        return payload
    error = payload.get("error") or {}
    raise MCPError(f"{error.get('code')}: {error.get('message')}")


def reset_confirmations(
    engagement_id: str,
    scenario: str = "differences",
    data_dir: Path | None = None,
) -> dict[str, Any]:
    return asyncio.run(reset_confirmations_async(engagement_id, scenario, data_dir))


async def _timed_call(
    session: ClientSession,
    tool: str,
    arguments: dict[str, Any],
    tool_calls: list[dict[str, Any]],
    server: str = "confirmations",
) -> dict[str, Any]:
    started = time.perf_counter()
    payload = await _call_once(session, tool, arguments)
    record: dict[str, Any] = {
        "server": server,
        "tool": tool,
        "status": "ok" if payload.get("ok") else "error",
        "duration_ms": int((time.perf_counter() - started) * 1000),
    }
    if not payload.get("ok"):
        record["error"] = payload.get("error")
    tool_calls.append(record)
    return payload


async def collect_fixed_asset_data_async(
    engagement_id: str,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    tool_calls: list[dict[str, Any]] = []
    result: dict[str, Any] = {
        "ok": False,
        "register": {},
        "policy": {},
        "trial_balance": {},
        "contracts": [],
        "error": None,
        "tool_calls": tool_calls,
    }
    try:
        async with _session("app.mcp_servers.erp_excel", data_dir) as session:
            for key, tool in (
                ("register", "read_fixed_asset_register"),
                ("policy", "read_fixed_asset_policy"),
                ("trial_balance", "read_trial_balance"),
            ):
                payload = await _timed_call(
                    session, tool, {"engagement_id": engagement_id}, tool_calls, server="erp_excel"
                )
                result[key] = payload
                if not payload.get("ok"):
                    result["error"] = payload.get("error")
                    return result
            contracts = await _timed_call(
                session, "read_contracts", {"engagement_id": engagement_id}, tool_calls, server="erp_excel"
            )
            if contracts.get("ok"):
                result["contracts"] = contracts.get("contracts", [])
            result["ok"] = True
            return result
    except Exception as exc:
        result["error"] = {"code": "MCP_TRANSPORT_ERROR", "message": str(exc), "retryable": True}
        return result


def collect_fixed_asset_data(
    engagement_id: str,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    return asyncio.run(collect_fixed_asset_data_async(engagement_id, data_dir))


async def collect_ar_ap_confirmations_async(
    engagement_id: str,
    kind: str,
    procedure_id: str,
    attempt: int = 0,
    item_ids: list[str] | None = None,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    tool_calls: list[dict[str, Any]] = []
    result: dict[str, Any] = {
        "ok": False,
        "kind": kind,
        "items": [],
        "selected": [],
        "confirmations": [],
        "responses": [],
        "attempt": attempt,
        "error": None,
        "tool_calls": tool_calls,
    }
    try:
        async with _session("app.mcp_servers.confirmations", data_dir) as session:
            listed = await _timed_call(session, "list_items", {
                "engagement_id": engagement_id,
                "kind": kind,
            }, tool_calls)
            if not listed.get("ok"):
                result["error"] = listed.get("error")
                return result
            items = listed.get("items", [])
            result["items"] = items
            by_id = {item.get("item_id"): item for item in items}
            if item_ids:
                missing = [item_id for item_id in item_ids if item_id not in by_id]
                if missing:
                    result["error"] = {
                        "code": "ITEM_NOT_FOUND",
                        "message": f"函证清单中没有项目：{', '.join(missing)}",
                        "retryable": False,
                    }
                    return result
                chosen = [by_id[item_id] for item_id in item_ids]
            else:
                chosen = [item for item in items if item.get("selected")]
            result["selected"] = chosen
            if not chosen:
                result["error"] = {
                    "code": "NO_SELECTED_ITEMS",
                    "message": "没有选中的函证项目",
                    "retryable": False,
                }
                return result
            sent = await _timed_call(session, "send", {
                "engagement_id": engagement_id,
                "item_ids": [item["item_id"] for item in chosen],
                "procedure_id": procedure_id,
            }, tool_calls)
            if not sent.get("ok"):
                result["error"] = sent.get("error")
                return result
            result["confirmations"] = sent.get("confirmations", [])
            confirmation_ids = [record["confirmation_id"] for record in result["confirmations"]]
            got = await _timed_call(session, "get_responses", {
                "engagement_id": engagement_id,
                "confirmation_ids": confirmation_ids,
                "attempt": int(attempt),
            }, tool_calls)
            if not got.get("ok"):
                result["error"] = got.get("error")
                return result
            result.update({
                "ok": True,
                "kind": listed.get("kind") or kind,
                "scenario": got.get("scenario"),
                "responses": got.get("responses", []),
            })
            return result
    except Exception as exc:
        result["error"] = {"code": "MCP_TRANSPORT_ERROR", "message": str(exc), "retryable": True}
        return result


def collect_ar_ap_confirmations(
    engagement_id: str,
    kind: str,
    procedure_id: str,
    attempt: int = 0,
    item_ids: list[str] | None = None,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    return asyncio.run(
        collect_ar_ap_confirmations_async(
            engagement_id, kind, procedure_id, attempt, item_ids, data_dir
        )
    )
