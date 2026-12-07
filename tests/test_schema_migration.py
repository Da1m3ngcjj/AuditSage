from __future__ import annotations

import sqlite3
from pathlib import Path

from app.db import Database


NEW_TABLES = {
    "audit_procedures",
    "workpapers",
    "workpaper_sections",
    "procedure_results",
    "evidence",
    "sample_plans",
    "sample_items",
    "exceptions",
    "signoffs",
    "confirmation_requests",
}


def _columns(db: Database, table: str) -> set[str]:
    return {row["name"] for row in db.fetchall(f'PRAGMA table_info("{table}")')}


def test_new_procedure_tables_and_columns(tmp_path: Path):
    db = Database(tmp_path / "fresh.db")
    try:
        tables = {
            row["name"]
            for row in db.fetchall("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert NEW_TABLES <= tables
        assert {
            "overall_materiality",
            "performance_materiality",
            "trivial_threshold",
            "materiality_basis",
        } <= _columns(db, "audit_engagements")
        assert "engine_version" in _columns(db, "audit_tasks")
        assert "procedure_id" in _columns(db, "citations")
        assert {
            "procedure_id",
            "workpaper_id",
            "amount",
            "retryable",
        } <= _columns(db, "findings")
        assert "procedure_id" in _columns(db, "subagent_results")
        assert {"scope", "procedure_id"} <= _columns(db, "review_decisions")
    finally:
        db.close()


def test_legacy_database_is_migrated_in_place(tmp_path: Path):
    path = tmp_path / "legacy.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE audit_engagements (
          id TEXT PRIMARY KEY,
          client_name TEXT NOT NULL,
          period_start TEXT NOT NULL,
          period_end TEXT NOT NULL,
          currency TEXT NOT NULL DEFAULT 'CNY',
          status TEXT NOT NULL DEFAULT 'active',
          created_at TEXT NOT NULL
        );
        CREATE TABLE audit_tasks (
          id TEXT PRIMARY KEY,
          engagement_id TEXT NOT NULL,
          type TEXT NOT NULL DEFAULT 'unknown',
          message TEXT NOT NULL,
          intent_json TEXT,
          status TEXT NOT NULL DEFAULT 'received',
          auto_retry_count INTEGER NOT NULL DEFAULT 0,
          human_rerun_count INTEGER NOT NULL DEFAULT 0,
          review_json TEXT,
          plan_json TEXT,
          citations_json TEXT,
          subagent_json TEXT,
          error TEXT,
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL,
          completed_at TEXT
        );
        CREATE TABLE citations (
          id TEXT PRIMARY KEY,
          task_id TEXT NOT NULL,
          standard_id TEXT NOT NULL,
          version TEXT NOT NULL,
          article TEXT NOT NULL,
          excerpt TEXT NOT NULL,
          source_url TEXT,
          chunk_id TEXT NOT NULL,
          effective_date TEXT,
          created_at TEXT NOT NULL
        );
        CREATE TABLE findings (
          id TEXT PRIMARY KEY,
          task_id TEXT NOT NULL,
          source TEXT NOT NULL,
          code TEXT NOT NULL,
          severity TEXT NOT NULL,
          message TEXT NOT NULL,
          evidence_ref TEXT,
          status TEXT NOT NULL DEFAULT 'open',
          created_at TEXT NOT NULL
        );
        CREATE TABLE subagent_results (
          id TEXT PRIMARY KEY,
          task_id TEXT NOT NULL,
          specialist TEXT NOT NULL,
          status TEXT NOT NULL,
          summary TEXT,
          evidence_refs_json TEXT,
          output_json TEXT,
          created_at TEXT NOT NULL
        );
        CREATE TABLE review_decisions (
          id TEXT PRIMARY KEY,
          task_id TEXT NOT NULL,
          decision TEXT NOT NULL,
          findings_count INTEGER NOT NULL DEFAULT 0,
          blocking_count INTEGER NOT NULL DEFAULT 0,
          retry_count INTEGER NOT NULL DEFAULT 0,
          reviewer TEXT NOT NULL,
          payload_json TEXT,
          created_at TEXT NOT NULL
        );
        INSERT INTO audit_engagements
          (id, client_name, period_start, period_end, created_at)
        VALUES ('eng_old', '旧项目', '2025-01-01', '2025-12-31', '2025-01-01T00:00:00Z');
        INSERT INTO audit_tasks
          (id, engagement_id, message, created_at, updated_at)
        VALUES ('task_old', 'eng_old', '旧任务', '2025-01-01T00:00:00Z', '2025-01-01T00:00:00Z');
        """
    )
    conn.commit()
    conn.close()

    db = Database(path)
    try:
        assert "engine_version" in _columns(db, "audit_tasks")
        task = db.fetchone("SELECT engine_version FROM audit_tasks WHERE id = 'task_old'")
        assert task["engine_version"] == "legacy"
        assert "procedure_id" in _columns(db, "findings")
        assert {
            "overall_materiality",
            "performance_materiality",
            "trivial_threshold",
            "materiality_basis",
        } <= _columns(db, "audit_engagements")
        tables = {
            row["name"]
            for row in db.fetchall("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert NEW_TABLES <= tables
    finally:
        db.close()
