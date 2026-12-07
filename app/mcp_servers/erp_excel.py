from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from docx import Document
from mcp.server.fastmcp import FastMCP
from openpyxl import load_workbook
from pypdf import PdfReader

from app.mcp_servers.common import engagement_dir, err, find_document, ok
from app.services import datasets


mcp = FastMCP("erp_excel")


def _csv_rows(path: Path) -> list[list[str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.reader(handle))


@mcp.tool()
def read_trial_balance(engagement_id: str) -> dict[str, Any]:
    """Read the trial balance workbook and return accounts and rows."""
    path = find_document(engagement_id, "试算平衡表")
    if path is None or path.suffix.lower() not in {".xlsx", ".xlsm"}:
        return err("FILE_NOT_FOUND", "trial balance workbook not found", retryable=False)
    workbook = load_workbook(path, data_only=True)
    rows: list[dict[str, Any]] = []
    accounts: list[dict[str, Any]] = []
    sheet = workbook["科目余额"] if "科目余额" in workbook.sheetnames else workbook.worksheets[0]
    for index, row in enumerate(sheet.iter_rows(values_only=True)):
        if index == 0 or not row or row[0] in (None, ""):
            continue
        rows.append({"code": str(row[0]), "name": row[1], "balance": float(row[2] or 0)})
    if "银行账户" in workbook.sheetnames:
        account_sheet = workbook["银行账户"]
        for index, row in enumerate(account_sheet.iter_rows(values_only=True)):
            if index == 0 or not row or row[0] in (None, ""):
                continue
            accounts.append({
                "account_id": str(row[0]),
                "bank_name": row[1],
                "account_no": str(row[2]),
                "account_type": row[3],
                "book_balance": float(row[4] or 0),
                "account_status": row[5],
            })
    return ok(
        path=str(path),
        rows=rows,
        bank_accounts=accounts,
        totals={
            "bank_deposits": round(sum(item["book_balance"] for item in accounts), 2),
            "short_term_loans": round(sum(item["balance"] for item in rows if item["code"] == "2001"), 2),
        },
    )


@mcp.tool()
def read_journal(engagement_id: str) -> dict[str, Any]:
    """Read the bank journal CSV."""
    path = find_document(engagement_id, "日记账")
    if path is None or path.suffix.lower() != ".csv":
        return err("FILE_NOT_FOUND", "bank journal not found", retryable=False)
    rows = _csv_rows(path)
    return ok(path=str(path), header=rows[0] if rows else [], rows=rows[1:])


@mcp.tool()
def read_bank_statement(engagement_id: str, bank_code: str) -> dict[str, Any]:
    """Read a bank statement CSV for icbc, ccb or cmb."""
    keywords = {"icbc": "工行", "ccb": "建行", "cmb": "招行"}
    bank_name = keywords.get(bank_code.lower())
    if bank_name is None:
        return err("BAD_BANK_CODE", f"unknown bank code {bank_code}", retryable=False)
    path = find_document(engagement_id, "对账单", bank_name)
    if path is None or path.suffix.lower() != ".csv":
        return err("FILE_NOT_FOUND", f"bank statement for {bank_code} not found", retryable=False)
    rows = _csv_rows(path)
    return ok(path=str(path), bank_code=bank_code, header=rows[0] if rows else [], rows=rows[1:])


@mcp.tool()
def read_contracts(engagement_id: str) -> dict[str, Any]:
    """Read contract documents and return their text."""
    directory = engagement_dir(engagement_id) / "documents"
    if not directory.exists():
        return err("FILE_NOT_FOUND", "documents directory not found", retryable=False)
    contracts = []
    for path in sorted(directory.glob("*")):
        if not any(keyword in path.name for keyword in ("合同", "担保")):
            continue
        try:
            if path.suffix.lower() == ".pdf":
                reader = PdfReader(str(path))
                text = "\n".join(page.extract_text() or "" for page in reader.pages)
            elif path.suffix.lower() == ".docx":
                document = Document(str(path))
                text = "\n".join(paragraph.text for paragraph in document.paragraphs if paragraph.text.strip())
            else:
                continue
            contracts.append({"file": path.name, "text": text})
        except Exception as exc:
            contracts.append({"file": path.name, "error": str(exc)})
    return ok(contracts=contracts)


def _read_dataset(engagement_id: str, key: str) -> dict[str, Any]:
    result = datasets.load_dataset(engagement_dir(engagement_id) / "documents", key)
    payload = result.to_dict()
    if not result.ok:
        first = result.errors[0]
        return err(first.code, first.message, retryable=False) | {"validation": payload}
    return ok(**payload)


@mcp.tool()
def read_fixed_asset_register(engagement_id: str) -> dict[str, Any]:
    """Read the fixed asset and intangible asset register."""
    return _read_dataset(engagement_id, "fixed_asset_register")


@mcp.tool()
def read_fixed_asset_policy(engagement_id: str) -> dict[str, Any]:
    """Read the depreciation and amortization policy table."""
    return _read_dataset(engagement_id, "fixed_asset_policy")


@mcp.tool()
def read_ar_aging(engagement_id: str) -> dict[str, Any]:
    """Read the accounts receivable aging table."""
    return _read_dataset(engagement_id, "ar_aging")


@mcp.tool()
def read_ap_aging(engagement_id: str) -> dict[str, Any]:
    """Read the accounts payable aging table."""
    return _read_dataset(engagement_id, "ap_aging")


@mcp.tool()
def read_confirmation_list(engagement_id: str) -> dict[str, Any]:
    """Read the AR/AP confirmation selection list."""
    return _read_dataset(engagement_id, "confirmation_list")


@mcp.tool()
def read_subsequent_receipts(engagement_id: str) -> dict[str, Any]:
    """Read subsequent cash receipts after the period end."""
    return _read_dataset(engagement_id, "subsequent_receipts")


@mcp.tool()
def read_subsequent_payments(engagement_id: str) -> dict[str, Any]:
    """Read subsequent cash payments after the period end."""
    return _read_dataset(engagement_id, "subsequent_payments")


if __name__ == "__main__":
    mcp.run()
