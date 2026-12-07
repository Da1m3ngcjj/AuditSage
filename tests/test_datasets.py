from __future__ import annotations

import csv
import hashlib
import json
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook, load_workbook

from app.config import Settings
from app.db import Database
from app.services.bootstrap import seed_all
from app.services.datasets import DATASET_SPECS, load_all_datasets, load_dataset
from app.services.documents import infer_category
from app.services.seed_data import FIXED_ASSETS


def test_infer_category_for_new_dataset_files():
    cases = {
        "13_固定资产及无形资产台账_2025.xlsx": "fixed_asset_register",
        "14_折旧摊销政策_2025.xlsx": "fixed_asset_policy",
        "15_应收账龄表_2025.xlsx": "ar_aging",
        "16_应付账龄表_2025.xlsx": "ap_aging",
        "17_往来函证清单_2025.xlsx": "confirmation_list",
        "18_期后回款_2025.csv": "subsequent_receipts",
        "19_期后付款_2025.csv": "subsequent_payments",
        "03_银行存款日记账_2025.csv": "journal",
        "02_试算平衡表_2025.xlsx": "trial_balance",
    }
    for filename, expected in cases.items():
        assert infer_category(filename) == expected


def _write_xlsx(path: Path, headers: list[str], rows: list[list[object]]) -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(headers)
    for row in rows:
        sheet.append(row)
    workbook.save(path)


def _write_csv(path: Path, headers: list[str], rows: list[list[object]]) -> None:
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(headers)
        writer.writerows(rows)


def test_seed_datasets_load_and_totals(environment):
    settings, _ = environment
    results = load_all_datasets(settings.engagement_dir / "documents")

    assert all(result.ok for result in results.values())
    fixed_assets = results["fixed_asset_register"]
    assert len(fixed_assets.rows) == 7
    assert len([row for row in fixed_assets.rows if row["asset_type"] == "固定资产"]) == 6
    assert len([row for row in fixed_assets.rows if row["asset_type"] == "无形资产"]) == 1
    fixed_cost = sum(
        (row["original_cost"] for row in fixed_assets.rows if row["asset_type"] == "固定资产"),
        Decimal("0"),
    )
    fixed_disposals = sum(
        (row["current_disposals"] for row in fixed_assets.rows if row["asset_type"] == "固定资产"),
        Decimal("0"),
    )
    assert fixed_cost == Decimal("30000000")
    assert fixed_disposals == Decimal("1500000")
    assert fixed_cost - fixed_disposals == Decimal("28500000")
    assert fixed_assets.totals["current_depreciation_book"] == Decimal("2085500.00")

    assert len(results["fixed_asset_policy"].rows) == 7
    assert len(results["ar_aging"].rows) == 5
    assert results["ar_aging"].totals["balance"] == Decimal("12000000.00")
    assert len(results["ap_aging"].rows) == 4
    assert results["ap_aging"].totals["balance"] == Decimal("9000000.00")
    assert len(results["confirmation_list"].rows) == 9
    assert results["confirmation_list"].totals["book_balance"] == Decimal("21000000.00")
    assert results["subsequent_receipts"].totals["amount"] == Decimal("5470000.00")
    assert results["subsequent_payments"].totals["amount"] == Decimal("4000000.00")


def test_templates_match_spec_headers(environment):
    settings, _ = environment
    for key, spec in DATASET_SPECS.items():
        path = settings.templates_dir / spec.template_filename
        assert path.exists(), key
        if spec.format == "xlsx":
            workbook = load_workbook(path)
            assert spec.sheet_title in workbook.sheetnames
            header = [cell.value for cell in workbook[spec.sheet_title][1]]
            assert "填写说明" in workbook.sheetnames
        else:
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                header = next(csv.reader(handle))
        assert header == [column.header for column in spec.columns], key


def test_validation_reports_missing_columns_duplicate_keys_and_bad_values(tmp_path):
    documents = tmp_path / "documents"
    documents.mkdir()

    spec = DATASET_SPECS["fixed_asset_register"]
    missing = documents / "missing_column.xlsx"
    headers = [column.header for column in spec.columns if column.header != "资产编号"]
    _write_xlsx(missing, headers, [])
    missing_result = load_dataset(documents, "fixed_asset_register", missing)
    assert "MISSING_REQUIRED_COLUMN" in {issue.code for issue in missing_result.errors}

    duplicate = documents / "duplicate_key.xlsx"
    headers = [column.header for column in spec.columns]
    first = FIXED_ASSETS[0].copy()
    second = FIXED_ASSETS[1].copy()
    second["asset_id"] = first["asset_id"]
    rows = [
        [row.get(column.field) for column in spec.columns]
        for row in (first, second)
    ]
    _write_xlsx(duplicate, headers, rows)
    duplicate_result = load_dataset(documents, "fixed_asset_register", duplicate)
    assert "DUPLICATE_KEY" in {issue.code for issue in duplicate_result.errors}

    bad_receipts = documents / "bad_receipts.csv"
    _write_csv(
        bad_receipts,
        ["日期", "客户编号", "金额", "发票号", "银行流水号"],
        [["2025-13-40", "CUST-001", "not-a-number", "INV-1", "B-1"]],
    )
    bad_result = load_dataset(documents, "subsequent_receipts", bad_receipts)
    assert bad_result.errors
    assert {issue.code for issue in bad_result.errors} == {"INVALID_VALUE"}

    unknown = documents / "unknown_column.csv"
    _write_csv(
        unknown,
        ["日期", "客户编号", "金额", "发票号", "银行流水号", "备注"],
        [["2026-01-01", "CUST-001", "1000.00", "INV-1", "B-1", "测试"]],
    )
    unknown_result = load_dataset(documents, "subsequent_receipts", unknown)
    assert unknown_result.ok
    assert "UNKNOWN_COLUMN" in {issue.code for issue in unknown_result.warnings}

    empty_amount = documents / "empty_amount.csv"
    _write_csv(
        empty_amount,
        ["日期", "客户编号", "金额", "发票号", "银行流水号"],
        [["2026-01-01", "CUST-001", "", "INV-1", "B-1"]],
    )
    empty_result = load_dataset(documents, "subsequent_receipts", empty_amount)
    assert empty_result.ok
    assert "EMPTY_NUMERIC" in {issue.code for issue in empty_result.warnings}
    assert empty_result.rows[0]["amount"] == Decimal("0")


def test_missing_dataset_file_returns_file_not_found(tmp_path):
    documents = tmp_path / "documents"
    documents.mkdir()
    result = load_dataset(documents, "ar_aging")
    assert not result.ok
    assert [issue.code for issue in result.errors] == ["FILE_NOT_FOUND"]


def test_seed_does_not_overwrite_existing_datasets_or_templates(tmp_path):
    settings = Settings(data_dir=tmp_path, llm_mode="fake")
    settings.ensure_dirs()
    db = Database(settings.db_path)
    try:
        seed_all(db, settings)
        dataset_path = settings.engagement_dir / "documents" / "18_期后回款_2025.csv"
        dataset_path.write_text("用户已修改的数据", encoding="utf-8")
        template_path = settings.templates_dir / "期后回款.csv"
        template_path.write_text("用户已修改的模板", encoding="utf-8")
        seed_all(db, settings)
        assert dataset_path.read_text(encoding="utf-8") == "用户已修改的数据"
        assert template_path.read_text(encoding="utf-8") == "用户已修改的模板"
        count = db.fetchone(
            "SELECT COUNT(*) AS n FROM engagement_documents WHERE engagement_id = ?",
            (settings.default_engagement_id,),
        )["n"]
        assert count == 19
    finally:
        db.close()


def test_existing_engagement_gets_only_missing_datasets(tmp_path):
    settings = Settings(data_dir=tmp_path, llm_mode="fake")
    settings.ensure_dirs()
    db = Database(settings.db_path)
    try:
        seed_all(db, settings)
        documents = settings.engagement_dir / "documents"
        missing_name = "15_应收账龄表_2025.xlsx"
        missing_path = documents / missing_name
        old_hash = hashlib.sha256((documents / "01_财务报表_2025.pdf").read_bytes()).hexdigest()
        missing_path.unlink()
        manifest_path = settings.engagement_dir / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["documents"] = [entry for entry in manifest["documents"] if entry["filename"] != missing_name]
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        db.execute(
            "DELETE FROM engagement_documents WHERE engagement_id = ? AND filename = ?",
            (settings.default_engagement_id, missing_name),
        )

        seed_all(db, settings)

        assert missing_path.exists()
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert missing_name in {entry["filename"] for entry in manifest["documents"]}
        row = db.fetchone(
            "SELECT filename FROM engagement_documents WHERE engagement_id = ? AND filename = ?",
            (settings.default_engagement_id, missing_name),
        )
        assert row is not None
        new_hash = hashlib.sha256((documents / "01_财务报表_2025.pdf").read_bytes()).hexdigest()
        assert new_hash == old_hash
    finally:
        db.close()
