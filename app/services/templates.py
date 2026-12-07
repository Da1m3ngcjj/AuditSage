from __future__ import annotations

import csv
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.services.datasets import DATASET_SPECS, ColumnSpec, DatasetSpec


KIND_LABELS = {
    "str": "文本",
    "decimal": "金额",
    "rate": "比率",
    "date": "日期",
    "int": "整数",
    "bool": "是/否",
}


def _write_xlsx_template(spec: DatasetSpec, path: Path) -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = spec.sheet_title
    headers = [column.header for column in spec.columns]
    sheet.append(headers)
    style_header(sheet, len(headers))
    for index, column in enumerate(spec.columns, start=1):
        width = max(12, min(30, len(column.header) * 2 + 4))
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.freeze_panes = "A2"

    notes = workbook.create_sheet("填写说明")
    notes.append(["字段", "是否必需", "类型", "允许值/说明"])
    style_header(notes, 4)
    for column in spec.columns:
        notes.append([
            column.header,
            "是" if column.required else "否",
            KIND_LABELS.get(column.kind, column.kind),
            _column_note(column),
        ])
    for index, width in enumerate((18, 12, 12, 52), start=1):
        notes.column_dimensions[get_column_letter(index)].width = width
    notes.append([])
    notes.append(["提示", "", "", "所有数据均为格式示例；请勿填写真实客户敏感信息。"])
    workbook.save(path)


def style_header(sheet, count: int) -> None:
    fill = PatternFill("solid", fgColor="DCE6F1")
    for index in range(1, count + 1):
        cell = sheet.cell(row=1, column=index)
        cell.font = Font(bold=True)
        cell.fill = fill
        cell.alignment = Alignment(horizontal="center", vertical="center")


def _column_note(column: ColumnSpec) -> str:
    if column.choices:
        return f"{column.note}；可选值：{'、'.join(column.choices)}" if column.note else f"可选值：{'、'.join(column.choices)}"
    if column.kind == "rate":
        return column.note or "可填 0.05 或 5%"
    if column.kind == "date":
        return column.note or "YYYY-MM-DD"
    if column.kind == "decimal":
        return column.note or "人民币金额，保留两位小数"
    return column.note


def _write_csv_template(spec: DatasetSpec, path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow([column.header for column in spec.columns])


def ensure_templates(data_dir: Path) -> Path:
    templates_dir = data_dir / "templates"
    templates_dir.mkdir(parents=True, exist_ok=True)
    for spec in DATASET_SPECS.values():
        path = templates_dir / spec.template_filename
        if path.exists():
            continue
        if spec.format == "xlsx":
            _write_xlsx_template(spec, path)
        else:
            _write_csv_template(spec, path)
    return templates_dir
