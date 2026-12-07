from __future__ import annotations

import csv
import hashlib
import json
import os
import shutil
from datetime import date, datetime
from pathlib import Path
from typing import Any

from docx import Document
from openpyxl import Workbook
from reportlab import rl_config
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.services.datasets import DATASET_SPECS
from app.services.documents import parse_file


ENGAGEMENT_ID = "eng_huaxin_2025"
CLIENT_NAME = "华信精密制造有限公司（虚构）"
SEED = 20251205
FIXED_TIME = datetime(2025, 12, 31, 23, 59, 59)
MATERIALITY = {
    "overall_materiality": 430000.00,
    "performance_materiality": 322500.00,
    "trivial_threshold": 10000.00,
    "materiality_basis": "营业收入的 0.5%（整体重要性 430,000.00；实际执行重要性 322,500.00；明显微小错报临界值 10,000.00；合成数据）",
}

BANK_ACCOUNTS = [
    {
        "account_id": "ba_001",
        "bank_code": "icbc",
        "bank_name": "工商银行苏州工业园区支行",
        "account_name": "华信精密制造有限公司",
        "account_no": "1102020509000123456",
        "account_type": "basic",
        "book_balance": 8650000.00,
        "account_status": "active",
    },
    {
        "account_id": "ba_002",
        "bank_code": "ccb",
        "bank_name": "建设银行苏州分行",
        "account_name": "华信精密制造有限公司",
        "account_no": "3205012345678901234",
        "account_type": "general",
        "book_balance": 2300000.00,
        "account_status": "active",
    },
    {
        "account_id": "ba_003",
        "bank_code": "cmb",
        "bank_name": "招商银行苏州分行",
        "account_name": "华信精密制造有限公司",
        "account_no": "5124012345678901",
        "account_type": "closed",
        "book_balance": 0.00,
        "account_status": "closed",
    },
]

TRIAL_BALANCE_ROWS = [
    ("1001", "库存现金", 50000.00),
    ("1002", "银行存款", 10950000.00),
    ("1122", "应收账款", 12000000.00),
    ("1123", "预付账款", 1500000.00),
    ("1221", "其他应收款", 1000000.00),
    ("1405", "存货", 15000000.00),
    ("1601", "固定资产", 28500000.00),
    ("1602", "累计折旧", 13596750.00),
    ("1701", "无形资产", 1500000.00),
    ("1702", "累计摊销", 450000.00),
    ("2202", "应付账款", 9000000.00),
    ("2211", "应付职工薪酬", 2000000.00),
    ("2221", "应交税费", 1500000.00),
    ("2001", "短期借款", 8000000.00),
    ("2501", "长期借款", 17500000.00),
    ("4001", "实收资本", 20000000.00),
    ("4002", "资本公积", 4000000.00),
    ("4101", "盈余公积", 2000000.00),
    ("4103", "未分配利润", 8000000.00),
    ("6001", "营业收入", 86000000.00),
    ("6401", "营业成本", 64000000.00),
    ("6602", "管理费用", 7800000.00),
    ("6603", "财务费用", 1200000.00),
    ("6601", "销售费用", 6800000.00),
]

JOURNAL_ROWS = [
    ("2025-07-01", "ba_001", "工行借款放款", 5000000.00, 0.00, 8537500.00),
    ("2025-09-01", "ba_002", "建行借款放款", 3000000.00, 0.00, 3000000.00),
    ("2025-12-20", "ba_001", "客户A回款", 1200000.00, 0.00, 9737500.00),
    ("2025-12-28", "ba_001", "支付供应商B", 0.00, 800000.00, 8937500.00),
    ("2025-12-28", "ba_002", "支付供应商B", 0.00, 800000.00, 2200000.00),
    ("2025-12-30", "ba_001", "支付供应商C", 0.00, 80000.00, 8857500.00),
    ("2025-12-31", "ba_001", "客户F回款", 80000.00, 0.00, 8937500.00),
    ("2025-12-31", "ba_001", "银行活期利息", 12500.00, 0.00, 8950000.00),
    ("2025-12-31", "ba_001", "工行转建行", 0.00, 300000.00, 8650000.00),
    ("2025-12-31", "ba_002", "支付供应商D", 0.00, 200000.00, 2000000.00),
    ("2025-12-31", "ba_002", "工行转入", 300000.00, 0.00, 2300000.00),
]

BANK_STATEMENTS = {
    "icbc": [
        ("2025-01-01", "期初余额", 0.00, 0.00, 3537500.00),
        ("2025-07-01", "贷款放款", 5000000.00, 0.00, 8537500.00),
        ("2025-12-20", "客户A回款", 1200000.00, 0.00, 9737500.00),
        ("2025-12-28", "支付供应商B", 0.00, 800000.00, 8937500.00),
        ("2025-12-31", "活期利息", 12500.00, 0.00, 8950000.00),
        ("2025-12-31", "转建行", 0.00, 300000.00, 8650000.00),
    ],
    "ccb": [
        ("2025-01-01", "期初余额", 0.00, 0.00, 0.00),
        ("2025-09-01", "贷款放款", 3000000.00, 0.00, 3000000.00),
        ("2025-12-28", "支付供应商B", 0.00, 800000.00, 2200000.00),
        ("2025-12-31", "支付供应商D", 0.00, 200000.00, 2000000.00),
        ("2025-12-31", "工行转入", 300000.00, 0.00, 2300000.00),
        ("2025-12-31", "贷款利息扣收", 0.00, 50000.00, 2250000.00),
    ],
    "cmb": [
        ("2025-01-01", "期初余额", 0.00, 0.00, 0.00),
        ("2025-06-30", "账户注销", 0.00, 0.00, 0.00),
    ],
}

FIXED_ASSETS = [
    {
        "asset_id": "FA-001",
        "asset_type": "固定资产",
        "asset_name": "生产厂房",
        "category": "房屋建筑物",
        "acquisition_date": "2018-01-01",
        "original_cost": 12000000.00,
        "residual_rate": 0.05,
        "useful_life_months": 240,
        "depreciation_method": "直线法",
        "accumulated_depreciation_begin": 3325000.00,
        "current_depreciation_book": 570000.00,
        "current_additions": 0.00,
        "current_disposals": 0.00,
        "disposal_date": None,
        "book_value_begin": 8675000.00,
        "physical_status": "正常",
    },
    {
        "asset_id": "FA-002",
        "asset_type": "固定资产",
        "asset_name": "数控机床A",
        "category": "数控设备",
        "acquisition_date": "2020-06-01",
        "original_cost": 8000000.00,
        "residual_rate": 0.05,
        "useful_life_months": 120,
        "depreciation_method": "直线法",
        "accumulated_depreciation_begin": 4180000.00,
        "current_depreciation_book": 748000.00,
        "current_additions": 0.00,
        "current_disposals": 0.00,
        "disposal_date": None,
        "book_value_begin": 3820000.00,
        "physical_status": "正常",
    },
    {
        "asset_id": "FA-003",
        "asset_type": "固定资产",
        "asset_name": "通用机床B",
        "category": "通用设备",
        "acquisition_date": "2021-03-01",
        "original_cost": 5000000.00,
        "residual_rate": 0.05,
        "useful_life_months": 120,
        "depreciation_method": "直线法",
        "accumulated_depreciation_begin": 2256250.00,
        "current_depreciation_book": 475000.00,
        "current_additions": 0.00,
        "current_disposals": 0.00,
        "disposal_date": None,
        "book_value_begin": 2743750.00,
        "physical_status": "正常",
    },
    {
        "asset_id": "FA-004",
        "asset_type": "固定资产",
        "asset_name": "运输车辆",
        "category": "运输设备",
        "acquisition_date": "2020-10-01",
        "original_cost": 2000000.00,
        "residual_rate": 0.05,
        "useful_life_months": 60,
        "depreciation_method": "直线法",
        "accumulated_depreciation_begin": 1900000.00,
        "current_depreciation_book": 0.00,
        "current_additions": 0.00,
        "current_disposals": 0.00,
        "disposal_date": None,
        "book_value_begin": 100000.00,
        "physical_status": "正常",
    },
    {
        "asset_id": "FA-005",
        "asset_type": "固定资产",
        "asset_name": "旧电子设备",
        "category": "电子设备",
        "acquisition_date": "2022-01-01",
        "original_cost": 1500000.00,
        "residual_rate": 0.05,
        "useful_life_months": 36,
        "depreciation_method": "直线法",
        "accumulated_depreciation_begin": 1425000.00,
        "current_depreciation_book": 0.00,
        "current_additions": 0.00,
        "current_disposals": 1500000.00,
        "disposal_date": "2025-09-30",
        "book_value_begin": 75000.00,
        "physical_status": "已处置",
    },
    {
        "asset_id": "FA-006",
        "asset_type": "固定资产",
        "asset_name": "办公家具",
        "category": "办公家具",
        "acquisition_date": "2025-07-01",
        "original_cost": 1500000.00,
        "residual_rate": 0.05,
        "useful_life_months": 60,
        "depreciation_method": "直线法",
        "accumulated_depreciation_begin": 0.00,
        "current_depreciation_book": 142500.00,
        "current_additions": 1500000.00,
        "current_disposals": 0.00,
        "disposal_date": None,
        "book_value_begin": 0.00,
        "physical_status": "正常",
    },
    {
        "asset_id": "IA-001",
        "asset_type": "无形资产",
        "asset_name": "生产管理软件",
        "category": "软件",
        "acquisition_date": "2023-01-01",
        "original_cost": 1500000.00,
        "residual_rate": 0.00,
        "useful_life_months": 120,
        "depreciation_method": "直线法",
        "accumulated_depreciation_begin": 300000.00,
        "current_depreciation_book": 150000.00,
        "current_additions": 0.00,
        "current_disposals": 0.00,
        "disposal_date": None,
        "book_value_begin": 1200000.00,
        "physical_status": "正常",
    },
]

DEPRECIATION_POLICIES = [
    {"category": "房屋建筑物", "depreciation_method": "直线法", "useful_life_months": 240, "residual_rate": 0.05, "effective_date": "2018-01-01"},
    {"category": "数控设备", "depreciation_method": "直线法", "useful_life_months": 120, "residual_rate": 0.05, "effective_date": "2020-01-01"},
    {"category": "通用设备", "depreciation_method": "直线法", "useful_life_months": 144, "residual_rate": 0.05, "effective_date": "2021-01-01"},
    {"category": "运输设备", "depreciation_method": "直线法", "useful_life_months": 60, "residual_rate": 0.05, "effective_date": "2020-01-01"},
    {"category": "电子设备", "depreciation_method": "直线法", "useful_life_months": 36, "residual_rate": 0.05, "effective_date": "2022-01-01"},
    {"category": "办公家具", "depreciation_method": "直线法", "useful_life_months": 60, "residual_rate": 0.05, "effective_date": "2025-01-01"},
    {"category": "软件", "depreciation_method": "直线法", "useful_life_months": 120, "residual_rate": 0.00, "effective_date": "2023-01-01"},
]

AR_AGING_ROWS = [
    {"item_id": "AR-001", "counterparty_id": "CUST-001", "counterparty_name": "客户A", "invoice_no": "INV-2025-001", "invoice_date": "2025-12-01", "due_date": "2026-01-15", "balance": 3500000.00, "currency": "CNY", "aging_bucket": "未到期"},
    {"item_id": "AR-002", "counterparty_id": "CUST-002", "counterparty_name": "客户B", "invoice_no": "INV-2025-002", "invoice_date": "2025-10-01", "due_date": "2025-10-31", "balance": 3000000.00, "currency": "CNY", "aging_bucket": "61-90天"},
    {"item_id": "AR-003", "counterparty_id": "CUST-003", "counterparty_name": "客户C", "invoice_no": "INV-2025-003", "invoice_date": "2025-06-15", "due_date": "2025-07-15", "balance": 2500000.00, "currency": "CNY", "aging_bucket": "91-180天"},
    {"item_id": "AR-004", "counterparty_id": "CUST-004", "counterparty_name": "客户D", "invoice_no": "INV-2025-004", "invoice_date": "2025-12-20", "due_date": "2026-01-20", "balance": 3500000.00, "currency": "CNY", "aging_bucket": "31-60天"},
    {"item_id": "AR-005", "counterparty_id": "CUST-005", "counterparty_name": "客户E", "invoice_no": "INV-2024-005", "invoice_date": "2024-12-01", "due_date": "2024-12-31", "balance": -500000.00, "currency": "CNY", "aging_bucket": "180天以上"},
]

AP_AGING_ROWS = [
    {"item_id": "AP-001", "counterparty_id": "SUP-001", "counterparty_name": "供应商A", "invoice_no": "AP-INV-2025-001", "invoice_date": "2025-11-01", "due_date": "2025-11-30", "balance": 5000000.00, "currency": "CNY", "aging_bucket": "31-60天"},
    {"item_id": "AP-002", "counterparty_id": "SUP-002", "counterparty_name": "供应商B", "invoice_no": "AP-INV-2025-002", "invoice_date": "2025-09-01", "due_date": "2025-09-30", "balance": 2500000.00, "currency": "CNY", "aging_bucket": "91-180天"},
    {"item_id": "AP-003", "counterparty_id": "SUP-003", "counterparty_name": "供应商C", "invoice_no": "AP-INV-2024-003", "invoice_date": "2024-12-01", "due_date": "2024-12-31", "balance": 2000000.00, "currency": "CNY", "aging_bucket": "180天以上"},
    {"item_id": "AP-004", "counterparty_id": "SUP-004", "counterparty_name": "供应商D", "invoice_no": "AP-INV-2025-004", "invoice_date": "2025-12-15", "due_date": "2026-01-15", "balance": -500000.00, "currency": "CNY", "aging_bucket": "未到期"},
]

CONFIRMATION_ITEMS = [
    {
        "item_id": row["item_id"],
        "kind": "应收",
        "counterparty_id": row["counterparty_id"],
        "counterparty_name": row["counterparty_name"],
        "contact_name": f"{row['counterparty_name']}财务负责人",
        "contact_address": "苏州市工业园区（虚构地址）",
        "book_balance": row["balance"],
        "selected": True,
        "selection_reason": "贷方余额需确认" if row["balance"] < 0 else "余额超过实际执行重要性",
    }
    for row in AR_AGING_ROWS
] + [
    {
        "item_id": row["item_id"],
        "kind": "应付",
        "counterparty_id": row["counterparty_id"],
        "counterparty_name": row["counterparty_name"],
        "contact_name": f"{row['counterparty_name']}财务负责人",
        "contact_address": "苏州市工业园区（虚构地址）",
        "book_balance": row["balance"],
        "selected": True,
        "selection_reason": "借方余额需确认" if row["balance"] < 0 else "余额超过实际执行重要性",
    }
    for row in AP_AGING_ROWS
]

SUBSEQUENT_RECEIPTS = [
    {"date": "2026-01-05", "counterparty_id": "CUST-002", "amount": 2970000.00, "invoice_no": "INV-2025-002", "bank_ref": "BANK-2026-001"},
    {"date": "2026-01-10", "counterparty_id": "CUST-003", "amount": 2500000.00, "invoice_no": "INV-2025-003", "bank_ref": "BANK-2026-002"},
]

SUBSEQUENT_PAYMENTS = [
    {"date": "2026-01-15", "counterparty_id": "SUP-001", "amount": 4000000.00, "invoice_no": "AP-INV-2025-001", "bank_ref": "BANK-2026-003"},
]

CONFIRMATION_RESPONSES = {
    "AR-001": {
        "status": "matched",
        "confirmed_balance": 3500000.00,
        "difference": 0.00,
        "difference_reason": None,
        "note": "余额一致",
    },
    "AR-002": {
        "status": "difference",
        "confirmed_balance": 2970000.00,
        "difference": -30000.00,
        "difference_reason": "客户已于 2025-12-31 付款 30,000.00，企业尚未入账",
        "evidence_refs": ["doc:subsequent_receipts:INV-2025-002"],
        "note": "差额已解释，需取得银行回单",
    },
    "AR-003": {
        "status": "no_response",
        "confirmed_balance": None,
        "difference": None,
        "difference_reason": None,
        "note": "未收到回函",
        "alternative_procedures": ["期后回款 2,500,000.00"],
    },
    "AR-004": {
        "status": "matched",
        "confirmed_balance": 3500000.00,
        "difference": 0.00,
        "difference_reason": None,
        "note": "余额一致",
    },
    "AR-005": {
        "status": "matched",
        "confirmed_balance": -500000.00,
        "difference": 0.00,
        "difference_reason": None,
        "note": "贷方余额已确认",
    },
    "AP-001": {
        "status": "matched",
        "confirmed_balance": 5000000.00,
        "difference": 0.00,
        "difference_reason": None,
        "note": "余额一致",
    },
    "AP-002": {
        "status": "difference",
        "confirmed_balance": 2475000.00,
        "difference": -25000.00,
        "difference_reason": None,
        "note": "差额 25,000.00 未解释",
    },
    "AP-003": {
        "status": "no_response",
        "confirmed_balance": None,
        "difference": None,
        "difference_reason": None,
        "note": "未收到回函",
        "alternative_procedures": [],
    },
    "AP-004": {
        "status": "matched",
        "confirmed_balance": -500000.00,
        "difference": 0.00,
        "difference_reason": None,
        "note": "借方余额已确认",
    },
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return f"sha256:{digest.hexdigest()}"


def _write_csv(path: Path, header: list[str], rows: list[tuple[Any, ...]]) -> None:
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def _excel_value(value: Any, kind: str) -> Any:
    if value is None:
        return None
    if kind in {"decimal", "rate"}:
        return float(value)
    if kind == "date" and isinstance(value, str):
        return date.fromisoformat(value)
    if kind == "bool":
        return "是" if value else "否"
    return value


def _write_spec_xlsx(path: Path, key: str, rows: list[dict[str, Any]]) -> None:
    spec = DATASET_SPECS[key]
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = spec.sheet_title
    sheet.append([column.header for column in spec.columns])
    for row in rows:
        sheet.append([_excel_value(row.get(column.field), column.kind) for column in spec.columns])
    sheet.freeze_panes = "A2"
    workbook.save(path)


def _write_spec_csv(path: Path, key: str, rows: list[dict[str, Any]]) -> None:
    spec = DATASET_SPECS[key]
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow([column.header for column in spec.columns])
        for row in rows:
            values = []
            for column in spec.columns:
                value = row.get(column.field)
                if value is None:
                    values.append("")
                elif column.kind == "bool":
                    values.append("是" if value else "否")
                elif column.kind in {"decimal", "rate"}:
                    values.append(format(float(value), ".2f") if column.kind == "decimal" else format(float(value), "f"))
                else:
                    values.append(value)
            writer.writerow(values)


def _set_docx_props(document: Document, title: str) -> None:
    props = document.core_properties
    props.title = title
    props.author = "AuditSage"
    props.created = FIXED_TIME
    props.modified = FIXED_TIME
    props.last_modified_by = "AuditSage"


def _register_pdf_font() -> None:
    try:
        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    except Exception:
        pass


def _pdf_styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle("CNTitle", parent=base["Title"], fontName="STSong-Light", fontSize=18, leading=24),
        "h": ParagraphStyle("CNHeading", parent=base["Heading2"], fontName="STSong-Light", fontSize=13, leading=18),
        "body": ParagraphStyle("CNBody", parent=base["BodyText"], fontName="STSong-Light", fontSize=10.5, leading=17),
    }


def _write_financial_statement(path: Path) -> None:
    rl_config.invariant = 1
    _register_pdf_font()
    styles = _pdf_styles()
    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=18 * mm, bottomMargin=18 * mm, title="华信精密制造有限公司2025年度财务报表")
    story = [
        Paragraph("华信精密制造有限公司（虚构）", styles["title"]),
        Paragraph("2025 年度财务报表（审计演示资料）", styles["body"]),
        Spacer(1, 8 * mm),
        Paragraph("资产负债表（简表）", styles["h"]),
    ]
    balance_rows = [
        ["项目", "2025-12-31", "项目", "2025-12-31"],
        ["货币资金", "11,000,000.00", "短期借款", "8,000,000.00"],
        ["应收账款", "12,000,000.00", "应付账款", "9,000,000.00"],
        ["存货", "15,000,000.00", "长期借款", "17,500,000.00"],
        ["固定资产", "30,000,000.00", "负债合计", "38,000,000.00"],
        ["资产总计", "72,000,000.00", "所有者权益合计", "34,000,000.00"],
    ]
    table = Table(balance_rows, colWidths=[42 * mm, 38 * mm, 42 * mm, 38 * mm])
    table.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), "STSong-Light"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#787878")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EBF0F5")),
        ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
    ]))
    story += [table, Spacer(1, 6 * mm), Paragraph("利润表（简表）", styles["h"])]
    income_rows = [
        ["项目", "2025 年度"],
        ["营业收入", "86,000,000.00"],
        ["营业成本", "64,000,000.00"],
        ["期间费用", "15,800,000.00"],
        ["净利润", "6,200,000.00"],
    ]
    income = Table(income_rows, colWidths=[80 * mm, 60 * mm])
    income.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), "STSong-Light"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#787878")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EBF0F5")),
        ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
    ]))
    story += [income, Spacer(1, 6 * mm), Paragraph("本报表为虚构数据，仅用于 AuditSage 功能验证，不对应任何真实主体。", styles["body"])]
    doc.build(story)


def _write_contract_pdf(path: Path, title: str, lines: list[str]) -> None:
    rl_config.invariant = 1
    _register_pdf_font()
    styles = _pdf_styles()
    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=20 * mm, bottomMargin=20 * mm, title=title)
    story = [Paragraph(title, styles["title"]), Spacer(1, 6 * mm)]
    for line in lines:
        story.append(Paragraph(line, styles["body"]))
        story.append(Spacer(1, 2 * mm))
    doc.build(story)


def _write_contract_docx(path: Path, title: str, lines: list[str]) -> None:
    document = Document()
    _set_docx_props(document, title)
    document.add_heading(title, level=1)
    for line in lines:
        document.add_paragraph(line)
    document.save(path)


def _write_xlsx(path: Path) -> dict[str, Any]:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "科目余额"
    sheet.append(["科目编码", "科目名称", "期末余额"])
    for code, name, amount in TRIAL_BALANCE_ROWS:
        sheet.append([code, name, amount])
    sheet.freeze_panes = "A2"

    accounts = workbook.create_sheet("银行账户")
    accounts.append(["账户ID", "银行", "账号", "账户类型", "账面余额", "状态"])
    for account in BANK_ACCOUNTS:
        accounts.append([
            account["account_id"],
            account["bank_name"],
            account["account_no"],
            account["account_type"],
            account["book_balance"],
            account["account_status"],
        ])
    accounts.freeze_panes = "A2"
    workbook.save(path)
    return {
        "rows": [{"code": code, "name": name, "balance": amount} for code, name, amount in TRIAL_BALANCE_ROWS],
        "bank_accounts": BANK_ACCOUNTS,
        "totals": {"bank_deposits": 10950000.00, "short_term_loans": 8000000.00},
    }


def _write_dataset_documents(documents_dir: Path, overwrite: bool = False) -> dict[str, dict[str, Any]]:
    documents_dir.mkdir(parents=True, exist_ok=True)
    dataset_documents = {
        "fixed_asset_register": ("13_固定资产及无形资产台账_2025.xlsx", FIXED_ASSETS),
        "fixed_asset_policy": ("14_折旧摊销政策_2025.xlsx", DEPRECIATION_POLICIES),
        "ar_aging": ("15_应收账龄表_2025.xlsx", AR_AGING_ROWS),
        "ap_aging": ("16_应付账龄表_2025.xlsx", AP_AGING_ROWS),
        "confirmation_list": ("17_往来函证清单_2025.xlsx", CONFIRMATION_ITEMS),
        "subsequent_receipts": ("18_期后回款_2025.csv", SUBSEQUENT_RECEIPTS),
        "subsequent_payments": ("19_期后付款_2025.csv", SUBSEQUENT_PAYMENTS),
    }
    generated: dict[str, dict[str, Any]] = {}
    for key, (filename, rows) in dataset_documents.items():
        path = documents_dir / filename
        if path.exists() and not overwrite:
            continue
        spec = DATASET_SPECS[key]
        if spec.format == "xlsx":
            _write_spec_xlsx(path, key, rows)
        else:
            _write_spec_csv(path, key, rows)
        generated[filename] = {"format": spec.format, "category": key}
    return generated


def _write_documents(documents_dir: Path) -> dict[str, dict[str, Any]]:
    documents_dir.mkdir(parents=True, exist_ok=True)
    generated: dict[str, dict[str, Any]] = {}

    path = documents_dir / "01_财务报表_2025.pdf"
    _write_financial_statement(path)
    generated[path.name] = {"format": "pdf", "category": "financial_statement"}

    path = documents_dir / "02_试算平衡表_2025.xlsx"
    trial_balance = _write_xlsx(path)
    generated[path.name] = {"format": "xlsx", "category": "trial_balance"}

    path = documents_dir / "03_银行存款日记账_2025.csv"
    _write_csv(path, ["日期", "账户ID", "摘要", "收入", "支出", "余额"], JOURNAL_ROWS)
    generated[path.name] = {"format": "csv", "category": "journal"}

    statements: dict[str, list[dict[str, Any]]] = {}
    for bank_code, bank_name in (("icbc", "工行"), ("ccb", "建行"), ("cmb", "招行")):
        path = documents_dir / f"0{4 + list(BANK_STATEMENTS).index(bank_code)}_银行对账单_{bank_name}_2025.csv"
        rows = BANK_STATEMENTS[bank_code]
        _write_csv(path, ["日期", "摘要", "收入", "支出", "余额"], rows)
        statements[bank_code] = [
            {"date": row[0], "description": row[1], "credit": row[2], "debit": row[3], "balance": row[4]}
            for row in rows
        ]
        generated[path.name] = {"format": "csv", "category": "bank_statement"}

    path = documents_dir / "07_借款合同_工行_2025.pdf"
    _write_contract_pdf(path, "流动资金借款合同（工商银行）", [
        "借款人：华信精密制造有限公司（虚构）",
        "贷款人：工商银行苏州工业园区支行",
        "借款金额：人民币 5,000,000.00 元",
        "借款期限：2025-07-01 至 2026-06-30",
        "利率：年利率 3.45%",
        "本文件为虚构演示资料。",
    ])
    generated[path.name] = {"format": "pdf", "category": "contract"}

    path = documents_dir / "08_借款合同_建行_2025.pdf"
    _write_contract_pdf(path, "流动资金借款合同（建设银行）", [
        "借款人：华信精密制造有限公司（虚构）",
        "贷款人：建设银行苏州分行",
        "借款金额：人民币 3,000,000.00 元",
        "借款期限：2025-09-01 至 2026-08-31",
        "利率：年利率 3.60%",
        "担保方式：厂房抵押",
        "本文件为虚构演示资料。",
    ])
    generated[path.name] = {"format": "pdf", "category": "contract"}

    path = documents_dir / "09_担保合同_华信贸易_2025.docx"
    _write_contract_docx(path, "保证合同（华信贸易）", [
        "保证人：华信精密制造有限公司（虚构）",
        "债权人：建设银行苏州分行",
        "被担保人：华信贸易有限公司（虚构关联方）",
        "担保金额：人民币 3,000,000.00 元",
        "保证方式：连带责任保证",
        "本文件为虚构演示资料。",
    ])
    generated[path.name] = {"format": "docx", "category": "contract"}

    path = documents_dir / "10_销售合同_客户A_2025.docx"
    _write_contract_docx(path, "销售合同（客户A）", [
        "销售方：华信精密制造有限公司（虚构）",
        "购买方：客户A（虚构）",
        "合同金额：人民币 1,200,000.00 元",
        "结算方式：银行转账",
        "本文件为虚构演示资料。",
    ])
    generated[path.name] = {"format": "docx", "category": "contract"}

    path = documents_dir / "11_采购合同_供应商B_2025.docx"
    _write_contract_docx(path, "采购合同（供应商B）", [
        "采购方：华信精密制造有限公司（虚构）",
        "供应方：供应商B（虚构）",
        "合同金额：人民币 800,000.00 元",
        "结算方式：银行转账",
        "本文件为虚构演示资料。",
    ])
    generated[path.name] = {"format": "docx", "category": "contract"}

    path = documents_dir / "12_账户注销证明_招行_2025.pdf"
    _write_contract_pdf(path, "招商银行账户注销证明", [
        "兹证明华信精密制造有限公司（虚构）在招商银行苏州分行开立的账户",
        "账号：5124012345678901",
        "已于 2025-06-30 办理注销，注销时账户余额为人民币 0.00 元。",
        "本文件为虚构演示资料。",
    ])
    generated[path.name] = {"format": "pdf", "category": "other"}

    generated.update(_write_dataset_documents(documents_dir, overwrite=True))

    return {
        "documents": generated,
        "trial_balance": trial_balance,
        "journal": [
            {"date": row[0], "account_id": row[1], "description": row[2], "credit": row[3], "debit": row[4], "balance": row[5]}
            for row in JOURNAL_ROWS
        ],
        "bank_statements": statements,
        "contracts": [
            {"file": "07_借款合同_工行_2025.pdf", "type": "loan", "bank_code": "icbc", "amount": 5000000.00},
            {"file": "08_借款合同_建行_2025.pdf", "type": "loan", "bank_code": "ccb", "amount": 3000000.00},
            {"file": "09_担保合同_华信贸易_2025.docx", "type": "guarantee", "bank_code": "ccb", "amount": 3000000.00},
        ],
    }


def _write_parsed(parsed_dir: Path, data: dict[str, Any], documents_dir: Path) -> None:
    parsed_dir.mkdir(parents=True, exist_ok=True)
    payloads = {
        "trial_balance.json": data["trial_balance"],
        "journal.json": {"rows": data["journal"]},
        "bank_statements.json": data["bank_statements"],
        "contracts.json": {"contracts": data["contracts"]},
        "financial_statement.json": {
            "revenue": 86000000.00,
            "net_profit": 6200000.00,
            "total_assets": 72000000.00,
            "total_liabilities": 38000000.00,
            "equity": 34000000.00,
            "bank_deposits": 10950000.00,
        },
    }
    for filename, meta in data["documents"].items():
        category = meta["category"]
        if category in DATASET_SPECS:
            payloads[f"{category}.json"] = parse_file(documents_dir / filename)
    for name, payload in payloads.items():
        (parsed_dir / name).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _write_manifest(engagement_dir: Path, documents: dict[str, dict[str, Any]]) -> None:
    entries = []
    for filename, meta in documents.items():
        entries.append(_manifest_entry(engagement_dir, filename, meta))
    (engagement_dir / "manifest.json").write_text(
        json.dumps({"engagement_id": ENGAGEMENT_ID, "seed": SEED, "documents": entries}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _manifest_entry(engagement_dir: Path, filename: str, meta: dict[str, Any]) -> dict[str, Any]:
    path = engagement_dir / "documents" / filename
    return {
        "filename": filename,
        "format": meta["format"],
        "category": meta["category"],
        "size": path.stat().st_size,
        "sha256": _sha256(path),
        "parse_status": "parsed",
    }


def _merge_manifest(engagement_dir: Path, added: dict[str, dict[str, Any]]) -> None:
    manifest_path = engagement_dir / "manifest.json"
    if not manifest_path.exists():
        _write_manifest(engagement_dir, added)
        return
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = manifest.setdefault("documents", [])
    existing = {entry.get("filename") for entry in entries}
    changed = False
    for filename, meta in added.items():
        if filename in existing:
            continue
        entries.append(_manifest_entry(engagement_dir, filename, meta))
        changed = True
    if changed:
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")


def _write_parsed_datasets(parsed_dir: Path, added: dict[str, dict[str, Any]], documents_dir: Path) -> None:
    parsed_dir.mkdir(parents=True, exist_ok=True)
    for filename, meta in added.items():
        category = meta["category"]
        if category not in DATASET_SPECS:
            continue
        payload = parse_file(documents_dir / filename)
        (parsed_dir / f"{category}.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )


def _ensure_confirmations_fixture(data_dir: Path) -> None:
    fixtures_dir = data_dir / "fixtures"
    fixtures_dir.mkdir(parents=True, exist_ok=True)
    path = fixtures_dir / "confirmations.json"
    if path.exists():
        return
    path.write_text(
        json.dumps(
            {"engagement_id": ENGAGEMENT_ID, "responses": CONFIRMATION_RESPONSES},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def _fixture_payload() -> dict[str, Any]:
    return {
        "engagement_id": ENGAGEMENT_ID,
        "accounts": BANK_ACCOUNTS,
        "responses": {
            "ba_001": {
                "status": "matched",
                "confirmed_balance": 8650000.00,
                "loan_balance": 5000000.00,
                "guarantee_amount": 0.00,
                "difference": 0.00,
                "difference_reason": None,
                "note": "存款、借款余额与账面一致",
            },
            "ba_002": {
                "status": "difference",
                "confirmed_balance": 2250000.00,
                "loan_balance": 3000000.00,
                "guarantee_amount": 3000000.00,
                "difference": -50000.00,
                "difference_reason": None,
                "explained_reason": "建设银行已于 2025-12-31 扣收贷款利息 50,000.00，企业日记账尚未入账",
                "note": "回函余额与账面不一致",
            },
            "ba_003": {
                "status": "no_response",
                "confirmed_balance": None,
                "loan_balance": None,
                "guarantee_amount": None,
                "difference": None,
                "difference_reason": None,
                "note": "账户已于 2025-06-30 注销，未收到回函",
                "alternative_procedures": ["核对招行对账单", "取得账户注销证明"],
            },
        },
    }


def _write_fixtures(data_dir: Path) -> None:
    fixtures_dir = data_dir / "fixtures"
    fixtures_dir.mkdir(parents=True, exist_ok=True)
    fixture_path = fixtures_dir / "bank_mock.json"
    fixture_path.write_text(json.dumps(_fixture_payload(), ensure_ascii=False, indent=2), encoding="utf-8")
    confirmations_path = fixtures_dir / "confirmations.json"
    confirmations_path.write_text(
        json.dumps(
            {"engagement_id": ENGAGEMENT_ID, "responses": CONFIRMATION_RESPONSES},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    mock_dir = data_dir / "mock"
    mock_dir.mkdir(parents=True, exist_ok=True)
    state = {
        "fixture": str(fixture_path),
        "flags": {"force_persistent_difference": False, "force_tool_error": False},
        "attempt": 0,
        "tool_calls": {},
        "tool_error_used": False,
        "responses": _fixture_payload()["responses"],
        "accounts": BANK_ACCOUNTS,
        "confirmations": {},
    }
    (mock_dir / "bank_state.json").write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def generate_demo_data(data_dir: Path, force: bool = False) -> Path:
    data_dir = data_dir.resolve()
    engagement_dir = data_dir / "engagements" / ENGAGEMENT_ID
    if (engagement_dir / "manifest.json").exists() and not force:
        added = _write_dataset_documents(engagement_dir / "documents", overwrite=False)
        if added:
            _write_parsed_datasets(engagement_dir / "parsed", added, engagement_dir / "documents")
            _merge_manifest(engagement_dir, added)
        _ensure_confirmations_fixture(data_dir)
        return engagement_dir
    if force and engagement_dir.exists():
        shutil.rmtree(engagement_dir)
    engagement_dir.mkdir(parents=True, exist_ok=True)
    data = _write_documents(engagement_dir / "documents")
    _write_parsed(engagement_dir / "parsed", data, engagement_dir / "documents")
    _write_manifest(engagement_dir, data["documents"])
    _write_fixtures(data_dir)
    for path in (engagement_dir / "outputs", engagement_dir / "runs", engagement_dir / "mock"):
        path.mkdir(parents=True, exist_ok=True)
    return engagement_dir
