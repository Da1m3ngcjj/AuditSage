from __future__ import annotations

import csv
import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from docx import Document
from openpyxl import load_workbook
from pypdf import PdfReader

from app.db import Database, new_id, utcnow


def infer_category(filename: str) -> str:
    name = filename.lower()
    if any(key in name for key in ("固定资产", "无形资产", "资产台账")):
        return "fixed_asset_register"
    if "折旧" in name and ("政策" in name or "摊销" in name):
        return "fixed_asset_policy"
    if "应收" in name and "账龄" in name:
        return "ar_aging"
    if "应付" in name and "账龄" in name:
        return "ap_aging"
    if "函证" in name and "清单" in name:
        return "confirmation_list"
    if "期后回款" in name:
        return "subsequent_receipts"
    if "期后付款" in name:
        return "subsequent_payments"
    if any(key in name for key in ("财务报表", "资产负债表", "利润表")):
        return "financial_statement"
    if "试算" in name or "科目余额" in name:
        return "trial_balance"
    if "日记账" in name:
        return "journal"
    if "对账单" in name:
        return "bank_statement"
    if any(key in name for key in ("合同", "担保", "借款")):
        return "contract"
    return "other"


def infer_format(filename: str) -> str:
    suffix = Path(filename).suffix.lower().lstrip(".")
    if suffix in {"xlsx", "xlsm"}:
        return "xlsx"
    if suffix in {"csv", "pdf", "docx"}:
        return suffix
    if suffix in {"xls", "doc"}:
        raise ValueError(f"暂不支持旧版 Office 格式：{suffix}")
    raise ValueError(f"暂不支持的文件格式：{suffix or 'unknown'}")


def _json_cell(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


def parse_file(path: Path) -> dict[str, Any]:
    fmt = infer_format(path.name)
    if fmt == "xlsx":
        workbook = load_workbook(path, data_only=True)
        sheets: dict[str, Any] = {}
        for sheet in workbook.worksheets:
            rows = []
            for row in sheet.iter_rows(values_only=True):
                if any(cell not in (None, "") for cell in row):
                    rows.append([_json_cell(cell) for cell in row])
            sheets[sheet.title] = rows
        return {"format": fmt, "sheets": sheets}
    if fmt == "csv":
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle))
        return {"format": fmt, "rows": rows}
    if fmt == "pdf":
        reader = PdfReader(str(path))
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
        return {"format": fmt, "text": text, "pages": len(reader.pages)}
    if fmt == "docx":
        document = Document(str(path))
        paragraphs = [paragraph.text for paragraph in document.paragraphs if paragraph.text.strip()]
        return {"format": fmt, "text": "\n".join(paragraphs), "paragraphs": paragraphs}
    raise ValueError(f"无法解析格式：{fmt}")


def add_document(
    db: Database,
    settings_data_dir: Path,
    engagement_dir: Path,
    engagement_id: str,
    source_path: Path,
    filename: str | None = None,
    category: str | None = None,
    move: bool = False,
) -> dict[str, Any]:
    original_name = filename or source_path.name
    fmt = infer_format(original_name)
    category = category or infer_category(original_name)
    document_id = new_id("doc")
    destination = engagement_dir / "documents" / f"{document_id}_{Path(original_name).name}"
    destination.parent.mkdir(parents=True, exist_ok=True)
    if move:
        source_path.replace(destination)
    else:
        destination.write_bytes(source_path.read_bytes())
    parsed_path = engagement_dir / "parsed" / f"{document_id}.json"
    error = None
    parse_status = "parsed"
    try:
        parsed = parse_file(destination)
        parsed_path.write_text(json.dumps(parsed, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as exc:
        parse_status = "failed"
        error = str(exc)
    db.insert("engagement_documents", {
        "id": document_id,
        "engagement_id": engagement_id,
        "filename": original_name,
        "format": fmt,
        "category": category,
        "storage_path": str(destination),
        "parse_status": parse_status,
        "parsed_artifact_path": str(parsed_path) if parse_status == "parsed" else None,
        "error": error,
        "created_at": utcnow(),
    })
    return {
        "id": document_id,
        "filename": original_name,
        "format": fmt,
        "category": category,
        "parse_status": parse_status,
        "error": error,
    }


def list_documents(db: Database, engagement_id: str) -> list[dict[str, Any]]:
    return db.fetchall(
        "SELECT id, filename, format, category, parse_status, error, created_at "
        "FROM engagement_documents WHERE engagement_id = ? ORDER BY created_at ASC",
        (engagement_id,),
    )
