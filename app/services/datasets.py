from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable

from openpyxl import load_workbook


@dataclass(frozen=True)
class ColumnSpec:
    field: str
    header: str
    kind: str = "str"
    required: bool = False
    unique: bool = False
    choices: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()
    note: str = ""


@dataclass(frozen=True)
class DatasetSpec:
    key: str
    template_filename: str
    format: str
    sheet_title: str
    keywords: tuple[str, ...]
    columns: tuple[ColumnSpec, ...]
    total_fields: tuple[str, ...] = ()


@dataclass(frozen=True)
class DatasetIssue:
    severity: str
    code: str
    message: str
    row: int | None = None
    column: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "severity": self.severity,
            "code": self.code,
            "message": self.message,
            "row": self.row,
            "column": self.column,
        }


@dataclass
class DatasetResult:
    key: str
    path: Path | None = None
    rows: list[dict[str, Any]] = field(default_factory=list)
    totals: dict[str, Decimal] = field(default_factory=dict)
    errors: list[DatasetIssue] = field(default_factory=list)
    warnings: list[DatasetIssue] = field(default_factory=list)
    header: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def to_dict(self, include_rows: bool = True) -> dict[str, Any]:
        return {
            "key": self.key,
            "path": str(self.path) if self.path else None,
            "rows": [_jsonable(row) for row in self.rows] if include_rows else [],
            "totals": {name: _decimal_text(value) for name, value in self.totals.items()},
            "errors": [issue.to_dict() for issue in self.errors],
            "warnings": [issue.to_dict() for issue in self.warnings],
            "header": list(self.header),
        }


def _aging_columns(counterparty_header: str, counterparty_aliases: tuple[str, ...] = ()) -> tuple[ColumnSpec, ...]:
    return (
        ColumnSpec("item_id", "项目编号", required=True, unique=True, aliases=("项目号", "明细编号")),
        ColumnSpec("counterparty_id", counterparty_header, required=True, aliases=counterparty_aliases),
        ColumnSpec("counterparty_name", counterparty_header.replace("编号", "名称"), required=True),
        ColumnSpec("invoice_no", "发票号", required=True, aliases=("发票号码",)),
        ColumnSpec("invoice_date", "开票日期", kind="date", required=True, aliases=("发票日期",)),
        ColumnSpec("due_date", "到期日", kind="date", required=True, aliases=("到期日期",)),
        ColumnSpec("balance", "余额", kind="decimal", required=True, aliases=("账面余额", "期末余额")),
        ColumnSpec("currency", "币种", required=True),
        ColumnSpec(
            "aging_bucket",
            "账龄区间",
            choices=("未到期", "1-30天", "31-60天", "61-90天", "91-180天", "180天以上"),
            aliases=("账龄", "账龄段"),
            note="可选；用于与按到期日重算的账龄比对",
        ),
    )


DATASET_SPECS: dict[str, DatasetSpec] = {
    "fixed_asset_register": DatasetSpec(
        key="fixed_asset_register",
        template_filename="固定资产及无形资产台账.xlsx",
        format="xlsx",
        sheet_title="资产台账",
        keywords=("固定资产", "台账"),
        columns=(
            ColumnSpec("asset_id", "资产编号", required=True, unique=True, aliases=("资产编码",)),
            ColumnSpec("asset_type", "资产类型", required=True, choices=("固定资产", "无形资产")),
            ColumnSpec("asset_name", "资产名称", required=True),
            ColumnSpec("category", "类别", required=True),
            ColumnSpec("acquisition_date", "购置日期", kind="date", required=True, aliases=("开始使用日期",)),
            ColumnSpec("original_cost", "原值", kind="decimal", required=True, aliases=("原价",)),
            ColumnSpec("residual_rate", "残值率", kind="rate", required=True, aliases=("残值比例",)),
            ColumnSpec("useful_life_months", "使用月数", kind="int", required=True, aliases=("折旧月数", "摊销月数")),
            ColumnSpec("depreciation_method", "折旧方法", required=True, aliases=("摊销方法",)),
            ColumnSpec(
                "accumulated_depreciation_begin",
                "期初累计折旧",
                kind="decimal",
                required=True,
                aliases=("期初累计摊销",),
            ),
            ColumnSpec(
                "current_depreciation_book",
                "本期账面折旧",
                kind="decimal",
                required=True,
                aliases=("本期账面摊销",),
            ),
            ColumnSpec("current_additions", "本期新增", kind="decimal", required=True),
            ColumnSpec("current_disposals", "本期处置", kind="decimal", required=True),
            ColumnSpec("disposal_date", "处置日期", kind="date", aliases=("减少日期",)),
            ColumnSpec("book_value_begin", "期初账面净值", kind="decimal", required=True, aliases=("期初净值",)),
            ColumnSpec("physical_status", "盘点状态", required=True, aliases=("资产状态",)),
        ),
        total_fields=(
            "original_cost",
            "accumulated_depreciation_begin",
            "current_depreciation_book",
            "current_additions",
            "current_disposals",
            "book_value_begin",
        ),
    ),
    "fixed_asset_policy": DatasetSpec(
        key="fixed_asset_policy",
        template_filename="折旧摊销政策.xlsx",
        format="xlsx",
        sheet_title="折旧政策",
        keywords=("折旧", "政策"),
        columns=(
            ColumnSpec("category", "类别", required=True, unique=True),
            ColumnSpec("depreciation_method", "折旧方法", required=True, aliases=("摊销方法",)),
            ColumnSpec("useful_life_months", "使用月数", kind="int", required=True, aliases=("折旧月数", "摊销月数")),
            ColumnSpec("residual_rate", "残值率", kind="rate", required=True, aliases=("残值比例",)),
            ColumnSpec("effective_date", "生效日期", kind="date", required=True),
        ),
    ),
    "ar_aging": DatasetSpec(
        key="ar_aging",
        template_filename="应收账龄表.xlsx",
        format="xlsx",
        sheet_title="应收账龄",
        keywords=("应收", "账龄"),
        columns=_aging_columns("客户编号", ("客户编码",)),
        total_fields=("balance",),
    ),
    "ap_aging": DatasetSpec(
        key="ap_aging",
        template_filename="应付账龄表.xlsx",
        format="xlsx",
        sheet_title="应付账龄",
        keywords=("应付", "账龄"),
        columns=_aging_columns("供应商编号", ("供应商编码",)),
        total_fields=("balance",),
    ),
    "confirmation_list": DatasetSpec(
        key="confirmation_list",
        template_filename="往来函证清单.xlsx",
        format="xlsx",
        sheet_title="函证清单",
        keywords=("函证", "清单"),
        columns=(
            ColumnSpec("item_id", "项目编号", required=True, unique=True),
            ColumnSpec("kind", "类型", required=True, choices=("应收", "应付")),
            ColumnSpec("counterparty_id", "对方编号", required=True),
            ColumnSpec("counterparty_name", "对方名称", required=True),
            ColumnSpec("contact_name", "联系人", aliases=("联系人姓名",)),
            ColumnSpec("contact_address", "联系地址", aliases=("地址",)),
            ColumnSpec("book_balance", "账面余额", kind="decimal", required=True),
            ColumnSpec("selected", "是否选中", kind="bool", required=True),
            ColumnSpec("selection_reason", "选择理由", aliases=("选取理由",)),
        ),
        total_fields=("book_balance",),
    ),
    "subsequent_receipts": DatasetSpec(
        key="subsequent_receipts",
        template_filename="期后回款.csv",
        format="csv",
        sheet_title="期后回款",
        keywords=("期后回款",),
        columns=(
            ColumnSpec("date", "日期", kind="date", required=True),
            ColumnSpec("counterparty_id", "客户编号", required=True, aliases=("客户编码",)),
            ColumnSpec("amount", "金额", kind="decimal", required=True),
            ColumnSpec("invoice_no", "发票号", required=True, aliases=("发票号码",)),
            ColumnSpec("bank_ref", "银行流水号", aliases=("流水号", "银行流水")),
        ),
        total_fields=("amount",),
    ),
    "subsequent_payments": DatasetSpec(
        key="subsequent_payments",
        template_filename="期后付款.csv",
        format="csv",
        sheet_title="期后付款",
        keywords=("期后付款",),
        columns=(
            ColumnSpec("date", "日期", kind="date", required=True),
            ColumnSpec("counterparty_id", "供应商编号", required=True, aliases=("供应商编码",)),
            ColumnSpec("amount", "金额", kind="decimal", required=True),
            ColumnSpec("invoice_no", "发票号", required=True, aliases=("发票号码",)),
            ColumnSpec("bank_ref", "银行流水号", aliases=("流水号", "银行流水")),
        ),
        total_fields=("amount",),
    ),
}


def _normalize_header(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "")).replace("\u3000", "").strip().lower()


def _decimal_text(value: Decimal) -> str:
    return format(value, "f")


def _jsonable(row: dict[str, Any]) -> dict[str, Any]:
    return {
        key: _decimal_text(value) if isinstance(value, Decimal) else value
        for key, value in row.items()
    }


def _parse_decimal(raw: Any) -> Decimal | None:
    if raw is None:
        return None
    if isinstance(raw, Decimal):
        return raw
    if isinstance(raw, (int, float)):
        return Decimal(str(raw))
    text = str(raw).strip().replace(",", "").replace("，", "")
    text = text.replace("¥", "").replace("￥", "").replace(" ", "")
    if not text:
        return None
    if text.startswith("(") and text.endswith(")"):
        text = f"-{text[1:-1]}"
    try:
        return Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"不是有效金额：{raw}") from exc


def _parse_rate(raw: Any) -> Decimal | None:
    if raw is None:
        return None
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        if text.endswith("%"):
            value = _parse_decimal(text[:-1])
            return value / Decimal("100") if value is not None else None
    value = _parse_decimal(raw)
    if value is None:
        return None
    if value > 1 and value <= 100:
        value = value / Decimal("100")
    return value


def _parse_int(raw: Any) -> int | None:
    value = _parse_decimal(raw)
    if value is None:
        return None
    if value != value.to_integral_value():
        raise ValueError(f"不是整数：{raw}")
    return int(value)


def _parse_date(raw: Any) -> str | None:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.date().isoformat()
    if isinstance(raw, date):
        return raw.isoformat()
    if isinstance(raw, (int, float)) and 20000 <= float(raw) <= 80000:
        return (date(1899, 12, 30) + timedelta(days=int(float(raw)))).isoformat()
    text = str(raw).strip()
    if not text:
        return None
    text = text.replace("年", "-").replace("月", "-").replace("日", "")
    text = text.replace("/", "-").replace(".", "-")
    if re.fullmatch(r"\d{8}", text):
        text = f"{text[:4]}-{text[4:6]}-{text[6:]}"
    try:
        return date.fromisoformat(text[:10]).isoformat()
    except ValueError as exc:
        raise ValueError(f"不是有效日期：{raw}") from exc


def _parse_bool(raw: Any) -> bool | None:
    if raw is None:
        return None
    if isinstance(raw, bool):
        return raw
    text = str(raw).strip().lower()
    if not text:
        return None
    if text in {"是", "true", "1", "y", "yes", "已选", "选中"}:
        return True
    if text in {"否", "false", "0", "n", "no", "未选", "未选中"}:
        return False
    raise ValueError(f"不是有效的是/否值：{raw}")


def _parse_str(raw: Any) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip()
    return text or None


def _parse_cell(raw: Any, column: ColumnSpec) -> Any:
    if column.kind == "decimal":
        return _parse_decimal(raw)
    if column.kind == "rate":
        return _parse_rate(raw)
    if column.kind == "int":
        return _parse_int(raw)
    if column.kind == "date":
        return _parse_date(raw)
    if column.kind == "bool":
        return _parse_bool(raw)
    return _parse_str(raw)


def _table_rows(path: Path) -> list[tuple[Any, ...]]:
    suffix = path.suffix.lower()
    if suffix in {".xlsx", ".xlsm"}:
        workbook = load_workbook(path, data_only=True)
        sheet = workbook.worksheets[0]
        return [row for row in sheet.iter_rows(values_only=True)]
    if suffix == ".csv":
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            return [tuple(row) for row in csv.reader(handle)]
    raise ValueError(f"不支持的数据集格式：{suffix or 'unknown'}")


def _is_empty_row(row: Iterable[Any]) -> bool:
    return not any(cell not in (None, "") for cell in row)


def find_dataset_file(documents_dir: Path, key: str) -> Path | None:
    spec = DATASET_SPECS.get(key)
    if spec is None:
        return None
    if not documents_dir.exists():
        return None
    files = sorted(documents_dir.glob("*"), key=lambda item: item.stat().st_mtime)
    for path in files:
        if not path.is_file():
            continue
        suffix = path.suffix.lower()
        if spec.format == "xlsx" and suffix not in {".xlsx", ".xlsm"}:
            continue
        if spec.format == "csv" and suffix != ".csv":
            continue
        if all(keyword in path.name for keyword in spec.keywords):
            return path
    return None


def load_dataset(documents_dir: Path, key: str, path: Path | None = None) -> DatasetResult:
    spec = DATASET_SPECS.get(key)
    if spec is None:
        return DatasetResult(
            key=key,
            errors=[DatasetIssue("error", "UNKNOWN_DATASET", f"未注册的数据集：{key}")],
        )
    source = path or find_dataset_file(documents_dir, key)
    if source is None:
        return DatasetResult(
            key=key,
            errors=[
                DatasetIssue(
                    "error",
                    "FILE_NOT_FOUND",
                    f"未找到 {spec.template_filename}；请上传包含“{'/'.join(spec.keywords)}”的 {spec.format} 文件",
                )
            ],
        )
    if not source.exists():
        return DatasetResult(
            key=key,
            path=source,
            errors=[DatasetIssue("error", "FILE_NOT_FOUND", f"文件不存在：{source}")],
        )
    try:
        raw_rows = _table_rows(source)
    except Exception as exc:
        return DatasetResult(
            key=key,
            path=source,
            errors=[DatasetIssue("error", "PARSE_FAILED", f"读取文件失败：{exc}")],
        )

    result = DatasetResult(key=key, path=source)
    header_index = next((index for index, row in enumerate(raw_rows) if not _is_empty_row(row)), None)
    if header_index is None:
        result.errors.append(DatasetIssue("error", "EMPTY_FILE", "文件为空"))
        return result

    raw_header = raw_rows[header_index]
    result.header = [str(cell).strip() if cell is not None else "" for cell in raw_header]
    field_for_header: dict[str, str] = {}
    column_for_field: dict[str, ColumnSpec] = {}
    for column in spec.columns:
        column_for_field[column.field] = column
        for name in (column.header, *column.aliases):
            field_for_header[_normalize_header(name)] = column.field

    column_index: dict[str, int] = {}
    seen_headers: set[str] = set()
    for index, header in enumerate(result.header):
        normalized = _normalize_header(header)
        if not normalized:
            continue
        if normalized in seen_headers:
            result.errors.append(
                DatasetIssue("error", "DUPLICATE_COLUMN", f"表头重复：{header}", row=header_index + 1, column=header)
            )
            continue
        seen_headers.add(normalized)
        field_name = field_for_header.get(normalized)
        if field_name is None:
            result.warnings.append(
                DatasetIssue(
                    "warning",
                    "UNKNOWN_COLUMN",
                    f"未知列“{header}”已忽略",
                    row=header_index + 1,
                    column=header,
                )
            )
            continue
        if field_name in column_index:
            result.errors.append(
                DatasetIssue(
                    "error",
                    "DUPLICATE_COLUMN",
                    f"同一字段出现多列：{column_for_field[field_name].header}",
                    row=header_index + 1,
                    column=header,
                )
            )
            continue
        column_index[field_name] = index

    for column in spec.columns:
        if column.required and column.field not in column_index:
            result.errors.append(
                DatasetIssue(
                    "error",
                    "MISSING_REQUIRED_COLUMN",
                    f"缺少必需列“{column.header}”",
                    row=header_index + 1,
                    column=column.header,
                )
            )

    if result.errors:
        return result

    unique_values: dict[str, set[Any]] = {
        column.field: set() for column in spec.columns if column.unique
    }
    for row_offset, raw_row in enumerate(raw_rows[header_index + 1 :], start=header_index + 2):
        if _is_empty_row(raw_row):
            continue
        row: dict[str, Any] = {}
        row_errors: list[DatasetIssue] = []
        for column in spec.columns:
            index = column_index.get(column.field)
            raw_value = raw_row[index] if index is not None and index < len(raw_row) else None
            parse_failed = False
            try:
                value = _parse_cell(raw_value, column)
            except ValueError as exc:
                row_errors.append(
                    DatasetIssue("error", "INVALID_VALUE", str(exc), row=row_offset, column=column.header)
                )
                value = None
                parse_failed = True
            if not parse_failed and (value is None or value == ""):
                if column.kind in {"decimal", "rate", "int"}:
                    value = Decimal("0") if column.kind != "int" else 0
                    result.warnings.append(
                        DatasetIssue(
                            "warning",
                            "EMPTY_NUMERIC",
                            f"“{column.header}”为空，按 0 处理",
                            row=row_offset,
                            column=column.header,
                        )
                    )
                elif column.required:
                    row_errors.append(
                        DatasetIssue(
                            "error",
                            "MISSING_VALUE",
                            f"必需值“{column.header}”为空",
                            row=row_offset,
                            column=column.header,
                        )
                    )
            if isinstance(value, str) and column.choices and value not in column.choices:
                row_errors.append(
                    DatasetIssue(
                        "error",
                        "INVALID_CHOICE",
                        f"“{column.header}”值“{value}”不在允许范围：{'、'.join(column.choices)}",
                        row=row_offset,
                        column=column.header,
                    )
                )
            row[column.field] = value

        if row_errors:
            result.errors.extend(row_errors)
            continue

        for field_name, values in unique_values.items():
            value = row.get(field_name)
            if value in values:
                result.errors.append(
                    DatasetIssue(
                        "error",
                        "DUPLICATE_KEY",
                        f"唯一键“{column_for_field[field_name].header}”重复：{value}",
                        row=row_offset,
                        column=column_for_field[field_name].header,
                    )
                )
                row_errors.append(result.errors[-1])
            else:
                values.add(value)

        if row_errors:
            continue
        result.rows.append(row)

    for field_name in spec.total_fields:
        result.totals[field_name] = sum(
            (row.get(field_name) or Decimal("0") for row in result.rows),
            Decimal("0"),
        )
    return result


def load_all_datasets(documents_dir: Path) -> dict[str, DatasetResult]:
    return {key: load_dataset(documents_dir, key) for key in DATASET_SPECS}
