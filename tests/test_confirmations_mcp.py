from __future__ import annotations

from decimal import Decimal

import pytest

from app.mcp_client import (
    MCPError,
    call_mcp_tool,
    collect_ar_ap_confirmations,
    list_mcp_tools,
    reset_confirmations,
)


ENGAGEMENT = "eng_huaxin_2025"


def _call(settings, tool, arguments):
    return call_mcp_tool("confirmations", tool, arguments, settings.data_dir)


def _collect(settings, kind, procedure_id="proc_test", attempt=0, item_ids=None):
    return collect_ar_ap_confirmations(
        settings.default_engagement_id, kind, procedure_id, attempt, item_ids, settings.data_dir
    )


def test_confirmation_tools_registered(environment):
    settings, _ = environment
    tools = list_mcp_tools("app.mcp_servers.confirmations", settings.data_dir)
    assert sorted(tools) == ["get_responses", "list_items", "reset", "send"]


def test_ar_list_send_get_and_reset_roundtrip(environment):
    settings, _ = environment
    reset_confirmations(settings.default_engagement_id, "clean", settings.data_dir)

    listed = _call(settings, "list_items", {"engagement_id": ENGAGEMENT, "kind": "ar"})
    assert listed["ok"] is True
    assert listed["kind"] == "应收"
    assert len(listed["items"]) == 5
    assert Decimal(listed["totals"]["book_balance"]) == Decimal("12000000")
    item_ids = [item["item_id"] for item in listed["items"] if item["selected"]]
    assert len(item_ids) == 5

    sent = _call(settings, "send", {
        "engagement_id": ENGAGEMENT,
        "item_ids": item_ids,
        "procedure_id": "proc_ar",
    })
    assert sent["ok"] is True
    assert len(sent["confirmations"]) == 5
    assert sent["confirmations"][0]["contact_name"]
    assert sent["confirmations"][0]["sent_at"]

    got = _call(settings, "get_responses", {
        "engagement_id": ENGAGEMENT,
        "confirmation_ids": sent["confirmation_ids"],
        "attempt": 0,
    })
    assert got["ok"] is True
    assert got["scenario"] == "clean"
    assert {row["status"] for row in got["responses"]} == {"matched"}

    reset = _call(settings, "reset", {"engagement_id": ENGAGEMENT, "scenario": "no_response"})
    assert reset["ok"] is True
    assert reset["scenario"] == "no_response"


def test_difference_partial_and_no_response_states(environment):
    settings, _ = environment
    reset_confirmations(settings.default_engagement_id, "differences", settings.data_dir)

    ar = _collect(settings, "ar", procedure_id="proc_ar")
    assert ar["ok"] is True
    rows = {row["item_id"]: row for row in ar["responses"]}
    assert rows["AR-001"]["status"] == "matched"
    assert rows["AR-002"]["status"] == "difference"
    assert rows["AR-002"]["difference_reason"]
    assert rows["AR-002"]["evidence_refs"] == ["doc:subsequent_receipts:INV-2025-002"]
    assert rows["AR-003"]["status"] == "no_response"
    assert rows["AR-003"]["alternative_procedures"]

    ap = _collect(settings, "ap", procedure_id="proc_ap")
    assert ap["ok"] is True
    ap_rows = {row["item_id"]: row for row in ap["responses"]}
    assert ap_rows["AP-001"]["status"] == "partial"
    assert ap_rows["AP-001"]["confirmed_balance"] == 4000000.0
    assert ap_rows["AP-001"]["difference"] == -1000000.0
    assert ap_rows["AP-001"]["difference_reason"]
    assert ap_rows["AP-001"]["evidence_refs"]
    assert ap_rows["AP-002"]["status"] == "difference"
    assert ap_rows["AP-002"]["difference_reason"] is None
    assert ap_rows["AP-003"]["status"] == "no_response"
    assert ap_rows["AP-003"]["alternative_procedures"] == []


def test_scenarios_are_reproducible(environment):
    settings, _ = environment

    def snapshot(payload):
        return [
            (
                row["item_id"],
                row["status"],
                row["confirmed_balance"],
                row["difference"],
                row["difference_reason"],
            )
            for row in payload["responses"]
        ]

    for scenario in ("differences", "no_response"):
        reset_confirmations(settings.default_engagement_id, scenario, settings.data_dir)
        first = _collect(settings, "ar", procedure_id="proc_ar")
        second = _collect(settings, "ar", procedure_id="proc_ar")
        assert first["ok"] is True and second["ok"] is True
        assert snapshot(first) == snapshot(second)


def test_tool_error_scenario_is_reproducible_and_retryable(environment):
    settings, _ = environment
    reset_confirmations(settings.default_engagement_id, "tool_error", settings.data_dir)

    failed = _collect(settings, "ar", procedure_id="proc_ar")
    assert failed["ok"] is False
    assert failed["error"]["retryable"] is True
    assert failed["tool_calls"][0]["status"] == "error"

    retried = _call(settings, "list_items", {"engagement_id": ENGAGEMENT, "kind": "ar"})
    assert retried["ok"] is True

    reset_confirmations(settings.default_engagement_id, "tool_error", settings.data_dir)
    again = _call(settings, "list_items", {"engagement_id": ENGAGEMENT, "kind": "ar"})
    assert again["ok"] is False
    assert again["error"]["retryable"] is True


def test_persistent_difference_stays_unexplained(environment):
    settings, _ = environment
    reset_confirmations(settings.default_engagement_id, "persistent_difference", settings.data_dir)

    ar = _collect(settings, "ar", procedure_id="proc_ar")
    rows = {row["item_id"]: row for row in ar["responses"]}
    assert rows["AR-002"]["status"] == "difference"
    assert rows["AR-002"]["difference_reason"] is None
    assert rows["AR-002"]["evidence_refs"] == []

    ap = _collect(settings, "ap", procedure_id="proc_ap")
    ap_rows = {row["item_id"]: row for row in ap["responses"]}
    assert ap_rows["AP-001"]["status"] == "matched"
    assert ap_rows["AP-002"]["status"] == "difference"
    assert ap_rows["AP-002"]["difference_reason"] is None


def test_unknown_scenario_and_item_rejected(environment):
    settings, _ = environment
    with pytest.raises(MCPError):
        reset_confirmations(settings.default_engagement_id, "bogus", settings.data_dir)

    reset_confirmations(settings.default_engagement_id, "differences", settings.data_dir)
    sent = _call(settings, "send", {
        "engagement_id": ENGAGEMENT,
        "item_ids": ["AR-999"],
        "procedure_id": "proc_x",
    })
    assert sent["ok"] is False
    assert sent["error"]["code"] == "ITEM_NOT_FOUND"
    assert sent["error"]["retryable"] is False

    collected = _collect(settings, "ar", procedure_id="proc_x", item_ids=["AR-999"])
    assert collected["ok"] is False
    assert collected["error"]["code"] == "ITEM_NOT_FOUND"


def test_collect_records_all_tool_calls(environment):
    settings, _ = environment
    reset_confirmations(settings.default_engagement_id, "clean", settings.data_dir)

    collected = _collect(settings, "ar", procedure_id="proc_flow")
    assert collected["ok"] is True
    assert [call["tool"] for call in collected["tool_calls"]] == ["list_items", "send", "get_responses"]
    assert all(call["status"] == "ok" for call in collected["tool_calls"])
    assert all("duration_ms" in call for call in collected["tool_calls"])
    assert len(collected["confirmations"]) == 5
    assert len(collected["responses"]) == 5
