from __future__ import annotations

from typing import Any

from app.mcp_client import collect_bank_confirmation_async
from app.specialists.base import SpecialistContext, SpecialistResult


def _as_float(value: Any, default: float = 0.0) -> float:
    if value in (None, ""):
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def normalize_bank(raw: dict[str, Any], attempt: int) -> dict[str, Any]:
    accounts = []
    responses = raw.get("responses", {})
    for account in raw.get("accounts", []):
        account_id = account["account_id"]
        payload = responses.get(account_id, {})
        response = payload.get("response", {}) if isinstance(payload, dict) else {}
        item = dict(account)
        item.update({
            "confirmation_status": response.get("status", "no_response"),
            "confirmed_balance": response.get("confirmed_balance"),
            "loan_balance": response.get("loan_balance"),
            "guarantee_amount": response.get("guarantee_amount"),
            "difference": response.get("difference"),
            "difference_reason": response.get("difference_reason"),
            "adjustment": response.get("adjustment"),
            "response_note": response.get("note"),
            "alternative_procedures": response.get("alternative_procedures", []),
            "evidence": response.get("evidence", []),
        })
        accounts.append(item)
    differences = [account for account in accounts if _as_float(account.get("difference")) != 0]
    no_response = [account for account in accounts if account.get("confirmation_status") == "no_response"]
    summary = f"函证 {len(accounts)} 个账户，差异 {len(differences)} 个，未回函 {len(no_response)} 个"
    return {
        "accounts": accounts,
        "confirmations": raw.get("confirmations", {}),
        "trial_balance": raw.get("trial_balance", {}),
        "journal": raw.get("journal", {}),
        "statements": raw.get("statements", {}),
        "contracts": raw.get("contracts", {}),
        "attempt": attempt,
        "summary": summary,
        "evidence_refs": ["mcp:bank_mock", "mcp:erp_excel"],
        "error": None,
    }


class LegacyBankConfirmationSpecialist:
    name = "bank_confirmation"
    area = "银行存款与函证"
    retrieval_hint = "银行函证 询证函 寄发 收回 控制 函证范围 回函差异 未回函 替代程序 审计工作底稿"

    def plan(self, intent: dict[str, Any], engagement: dict[str, Any]) -> list[dict[str, Any]]:
        return [{
            "specialist": self.name,
            "objective": "对全部银行账户、借款和担保实施函证，并处理回函差异与未回函事项",
            "inputs": ["trial_balance", "bank_journal", "bank_statements"],
            "expected_outputs": ["bank_accounts", "confirmations", "differences", "pending"],
        }]

    async def execute(self, ctx: SpecialistContext) -> SpecialistResult:
        attempt = int(ctx.attempt)
        engagement_id = ctx.task["engagement_id"]
        try:
            raw = await collect_bank_confirmation_async(engagement_id, attempt, ctx.settings.data_dir)
            data = normalize_bank(raw, attempt)
            tool_calls = [{"server": "erp_excel", "tool": tool} for tool in (
                "read_trial_balance", "read_journal", "read_bank_statement", "read_contracts",
            )]
            for account in data["accounts"]:
                tool_calls.append({"server": "bank_mock", "tool": "send_confirmation", "account_id": account["account_id"]})
                tool_calls.append({"server": "bank_mock", "tool": "get_response", "account_id": account["account_id"]})
            return SpecialistResult(
                status="succeeded",
                summary=data["summary"],
                evidence=[
                    {"kind": "mcp", "source": "mcp:bank_mock", "description": "银行函证回函记录"},
                    {"kind": "mcp", "source": "mcp:erp_excel", "description": "试算平衡表、日记账与对账单"},
                ],
                metrics={"tool_calls": tool_calls},
                result_json=data,
            )
        except Exception as exc:
            data = {
                "error": str(exc),
                "accounts": [],
                "attempt": attempt,
                "summary": "银行函证专员执行失败",
                "evidence_refs": [],
            }
            return SpecialistResult(
                status="failed",
                summary=data["summary"],
                metrics={"error": str(exc)},
                result_json=data,
            )

    def review(self, ctx: SpecialistContext, result: SpecialistResult) -> list[dict[str, Any]]:
        procedure_id = ctx.procedure.get("id")
        data = result.result_json or {}
        if data.get("error"):
            return [self._finding(
                procedure_id,
                "MCP_TOOL_ERROR",
                "blocking",
                f"银行函证工具调用失败：{data['error']}",
                "mcp:bank_mock",
                retryable=True,
            )]

        findings = list(result.findings)
        for account in data.get("accounts", []):
            account_id = account["account_id"]
            status = account.get("confirmation_status")
            difference = account.get("difference")
            reason = account.get("difference_reason")
            if status == "matched":
                confirmed = _as_float(account.get("confirmed_balance"))
                book = _as_float(account.get("book_balance"))
                if abs(confirmed - book) > 0.01:
                    findings.append(self._finding(
                        procedure_id,
                        f"BANK_BALANCE_MISMATCH_{account_id}",
                        "blocking",
                        f"{account['bank_name']} 回函余额 {confirmed:,.2f} 与账面 {book:,.2f} 不一致",
                        f"mcp:bank_mock:{account_id}",
                        amount=confirmed - book,
                        retryable=True,
                    ))
            elif status == "difference":
                if difference in (None, 0, 0.0) and reason:
                    findings.append(self._finding(
                        procedure_id,
                        f"BANK_DIFF_{account_id}",
                        "warning",
                        f"{account['bank_name']} 回函差额已解释：{reason}",
                        f"mcp:bank_mock:{account_id}",
                    ))
                elif reason:
                    findings.append(self._finding(
                        procedure_id,
                        f"BANK_DIFF_EXPLAINED_{account_id}",
                        "warning",
                        f"{account['bank_name']} 回函差额 {_as_float(difference):,.2f} 已解释：{reason}",
                        f"mcp:bank_mock:{account_id}",
                        amount=_as_float(difference),
                    ))
                else:
                    findings.append(self._finding(
                        procedure_id,
                        "CROSS_FOOT_BANK_DIFFERENCE",
                        "blocking",
                        f"{account['bank_name']} 回函差额 {_as_float(difference):,.2f} 原因尚未解释",
                        f"mcp:bank_mock:{account_id}",
                        amount=_as_float(difference),
                        retryable=True,
                    ))
            elif status == "no_response":
                alternatives = account.get("alternative_procedures") or []
                if alternatives:
                    findings.append(self._finding(
                        procedure_id,
                        f"BANK_NO_RESPONSE_{account_id}",
                        "warning",
                        (
                            f"{account['bank_name']} 未回函；已执行替代程序：{'、'.join(alternatives)}；"
                            "请在待补事项中确认结论"
                        ),
                        f"mcp:bank_mock:{account_id}",
                    ))
                else:
                    findings.append(self._finding(
                        procedure_id,
                        f"BANK_NO_RESPONSE_{account_id}",
                        "blocking",
                        f"{account['bank_name']} 未回函且没有替代程序",
                        f"mcp:bank_mock:{account_id}",
                    ))
            else:
                findings.append(self._finding(
                    procedure_id,
                    f"BANK_STATUS_UNKNOWN_{account_id}",
                    "blocking",
                    f"{account['bank_name']} 函证状态未知：{status}",
                    f"mcp:bank_mock:{account_id}",
                ))
        return findings

    @staticmethod
    def _finding(
        procedure_id: str | None,
        code: str,
        severity: str,
        message: str,
        evidence_ref: str,
        amount: float | None = None,
        retryable: bool = False,
    ) -> dict[str, Any]:
        return {
            "source": "rule",
            "code": code,
            "severity": severity,
            "message": message,
            "evidence_ref": evidence_ref,
            "procedure_id": procedure_id,
            "workpaper_id": None,
            "amount": amount,
            "retryable": retryable,
        }
