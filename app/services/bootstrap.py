from __future__ import annotations

import json
from pathlib import Path

from app.config import Settings
from app.db import Database, new_id, utcnow
from app.rag.corpus import CHUNKS
from app.services.seed_data import CLIENT_NAME, ENGAGEMENT_ID, MATERIALITY, generate_demo_data
from app.services.templates import ensure_templates


def seed_standards(db: Database, settings: Settings) -> None:
    settings.standards_path.parent.mkdir(parents=True, exist_ok=True)
    settings.standards_path.write_text(json.dumps(CHUNKS, ensure_ascii=False, indent=2), encoding="utf-8")
    for chunk in CHUNKS:
        db.execute(
            "INSERT OR REPLACE INTO standards_chunks "
            "(chunk_id, standard_id, title, version, effective_date, chapter, article, text, source_url, hash) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                chunk["chunk_id"],
                chunk["standard_id"],
                chunk["title"],
                chunk["version"],
                chunk["effective_date"],
                chunk["chapter"],
                chunk["article"],
                chunk["text"],
                chunk["source_url"],
                chunk["hash"],
            ),
        )


def seed_engagement(db: Database, settings: Settings) -> None:
    generate_demo_data(settings.data_dir)
    engagement = db.fetchone(
        "SELECT id, overall_materiality, performance_materiality, trivial_threshold, materiality_basis "
        "FROM audit_engagements WHERE id = ?",
        (ENGAGEMENT_ID,),
    )
    if engagement is None:
        db.insert("audit_engagements", {
            "id": ENGAGEMENT_ID,
            "client_name": CLIENT_NAME,
            "period_start": "2025-01-01",
            "period_end": "2025-12-31",
            "currency": "CNY",
            "status": "active",
            "created_at": utcnow(),
            **MATERIALITY,
        })
    else:
        missing = {key: value for key, value in MATERIALITY.items() if engagement.get(key) in (None, "")}
        if missing:
            db.update("audit_engagements", ENGAGEMENT_ID, missing)
    manifest_path = settings.engagement_dir / "manifest.json"
    if not manifest_path.exists():
        return
    existing = {
        row["filename"]
        for row in db.fetchall(
            "SELECT filename FROM engagement_documents WHERE engagement_id = ?",
            (ENGAGEMENT_ID,),
        )
    }
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for entry in manifest.get("documents", []):
        if entry["filename"] in existing:
            continue
        document_path = settings.engagement_dir / "documents" / entry["filename"]
        parsed_path = _parsed_path_for(settings.engagement_dir, entry["category"], settings.engagement_dir / "parsed")
        db.insert("engagement_documents", {
            "id": new_id("doc"),
            "engagement_id": ENGAGEMENT_ID,
            "filename": entry["filename"],
            "format": entry["format"],
            "category": entry["category"],
            "storage_path": str(document_path),
            "parse_status": entry.get("parse_status", "parsed"),
            "parsed_artifact_path": str(parsed_path) if parsed_path.exists() else None,
            "error": None,
            "created_at": utcnow(),
        })


def _parsed_path_for(engagement_dir: Path, category: str, parsed_dir: Path) -> Path:
    mapping = {
        "trial_balance": parsed_dir / "trial_balance.json",
        "journal": parsed_dir / "journal.json",
        "bank_statement": parsed_dir / "bank_statements.json",
        "contract": parsed_dir / "contracts.json",
        "financial_statement": parsed_dir / "financial_statement.json",
        "fixed_asset_register": parsed_dir / "fixed_asset_register.json",
        "fixed_asset_policy": parsed_dir / "fixed_asset_policy.json",
        "ar_aging": parsed_dir / "ar_aging.json",
        "ap_aging": parsed_dir / "ap_aging.json",
        "confirmation_list": parsed_dir / "confirmation_list.json",
        "subsequent_receipts": parsed_dir / "subsequent_receipts.json",
        "subsequent_payments": parsed_dir / "subsequent_payments.json",
    }
    return mapping.get(category, parsed_dir / f"{category}.json")


def seed_all(db: Database, settings: Settings) -> None:
    seed_standards(db, settings)
    ensure_templates(settings.data_dir)
    if settings.seed_engagement:
        seed_engagement(db, settings)
