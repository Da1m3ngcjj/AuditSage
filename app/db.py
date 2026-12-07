from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_engagements (
  id TEXT PRIMARY KEY,
  client_name TEXT NOT NULL,
  period_start TEXT NOT NULL,
  period_end TEXT NOT NULL,
  currency TEXT NOT NULL DEFAULT 'CNY',
  status TEXT NOT NULL DEFAULT 'active',
  overall_materiality REAL,
  performance_materiality REAL,
  trivial_threshold REAL,
  materiality_basis TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS engagement_documents (
  id TEXT PRIMARY KEY,
  engagement_id TEXT NOT NULL,
  filename TEXT NOT NULL,
  format TEXT NOT NULL,
  category TEXT NOT NULL,
  storage_path TEXT NOT NULL,
  parse_status TEXT NOT NULL DEFAULT 'pending',
  parsed_artifact_path TEXT,
  error TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_tasks (
  id TEXT PRIMARY KEY,
  engagement_id TEXT NOT NULL,
  type TEXT NOT NULL DEFAULT 'unknown',
  message TEXT NOT NULL,
  intent_json TEXT,
  status TEXT NOT NULL DEFAULT 'received',
  engine_version TEXT NOT NULL DEFAULT 'legacy',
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

CREATE TABLE IF NOT EXISTS task_plans (
  id TEXT PRIMARY KEY,
  task_id TEXT NOT NULL,
  version INTEGER NOT NULL,
  procedures_json TEXT NOT NULL,
  confirmed_by TEXT,
  confirmed_at TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_runs (
  id TEXT PRIMARY KEY,
  task_id TEXT NOT NULL,
  node TEXT NOT NULL,
  actor TEXT NOT NULL,
  model TEXT NOT NULL DEFAULT 'none',
  status TEXT NOT NULL,
  input_ref TEXT,
  output_ref TEXT,
  token_usage_json TEXT,
  error_json TEXT,
  started_at TEXT NOT NULL,
  ended_at TEXT,
  duration_ms INTEGER
);

CREATE TABLE IF NOT EXISTS subagent_results (
  id TEXT PRIMARY KEY,
  task_id TEXT NOT NULL,
  procedure_id TEXT,
  specialist TEXT NOT NULL,
  status TEXT NOT NULL,
  summary TEXT,
  evidence_refs_json TEXT,
  output_json TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS review_decisions (
  id TEXT PRIMARY KEY,
  task_id TEXT NOT NULL,
  scope TEXT NOT NULL DEFAULT 'task',
  procedure_id TEXT,
  decision TEXT NOT NULL,
  findings_count INTEGER NOT NULL DEFAULT 0,
  blocking_count INTEGER NOT NULL DEFAULT 0,
  retry_count INTEGER NOT NULL DEFAULT 0,
  reviewer TEXT NOT NULL,
  payload_json TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS findings (
  id TEXT PRIMARY KEY,
  task_id TEXT NOT NULL,
  procedure_id TEXT,
  workpaper_id TEXT,
  source TEXT NOT NULL,
  code TEXT NOT NULL,
  severity TEXT NOT NULL,
  message TEXT NOT NULL,
  evidence_ref TEXT,
  amount REAL,
  retryable INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'open',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS citations (
  id TEXT PRIMARY KEY,
  task_id TEXT NOT NULL,
  procedure_id TEXT,
  standard_id TEXT NOT NULL,
  version TEXT NOT NULL,
  article TEXT NOT NULL,
  excerpt TEXT NOT NULL,
  source_url TEXT,
  chunk_id TEXT NOT NULL,
  effective_date TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS prompt_sheets (
  id TEXT PRIMARY KEY,
  task_id TEXT NOT NULL,
  version INTEGER NOT NULL DEFAULT 1,
  template_version TEXT NOT NULL DEFAULT 'generic-v1',
  status TEXT NOT NULL DEFAULT 'draft',
  json_path TEXT,
  xlsx_path TEXT,
  confirmed_by TEXT,
  confirmed_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS prompt_sheet_sections (
  id TEXT PRIMARY KEY,
  sheet_id TEXT NOT NULL,
  section_key TEXT NOT NULL,
  title TEXT NOT NULL,
  content_json TEXT NOT NULL,
  "order" INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS bank_accounts (
  id TEXT PRIMARY KEY,
  engagement_id TEXT NOT NULL,
  bank_name TEXT NOT NULL,
  account_name TEXT NOT NULL,
  account_no TEXT NOT NULL,
  account_type TEXT NOT NULL,
  book_balance REAL NOT NULL,
  account_status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS bank_confirmations (
  id TEXT PRIMARY KEY,
  account_id TEXT NOT NULL,
  letter_path TEXT,
  sent_at TEXT,
  response_status TEXT,
  confirmed_balance REAL,
  loan_balance REAL,
  guarantee_amount REAL,
  difference_amount REAL,
  difference_reason TEXT
);

CREATE TABLE IF NOT EXISTS confirmation_responses (
  id TEXT PRIMARY KEY,
  confirmation_id TEXT NOT NULL,
  status TEXT NOT NULL,
  confirmed_balance REAL,
  loan_balance REAL,
  guarantee_amount REAL,
  response_date TEXT,
  note TEXT
);

CREATE TABLE IF NOT EXISTS audit_events (
  id TEXT PRIMARY KEY,
  engagement_id TEXT,
  task_id TEXT,
  actor TEXT NOT NULL,
  event_type TEXT NOT NULL,
  payload_json TEXT,
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_audit_events_task ON audit_events(task_id, created_at);
CREATE INDEX IF NOT EXISTS idx_audit_events_engagement ON audit_events(engagement_id, created_at);
CREATE INDEX IF NOT EXISTS idx_agent_runs_task ON agent_runs(task_id, started_at);
CREATE INDEX IF NOT EXISTS idx_findings_task ON findings(task_id, created_at);

CREATE TABLE IF NOT EXISTS standards_chunks (
  chunk_id TEXT PRIMARY KEY,
  standard_id TEXT NOT NULL,
  title TEXT NOT NULL,
  version TEXT NOT NULL,
  effective_date TEXT,
  chapter TEXT,
  article TEXT NOT NULL,
  text TEXT NOT NULL,
  source_url TEXT,
  hash TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS task_artifacts (
  id TEXT PRIMARY KEY,
  task_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  path TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_procedures (
  id TEXT PRIMARY KEY,
  engagement_id TEXT NOT NULL,
  task_id TEXT NOT NULL,
  plan_version INTEGER NOT NULL,
  specialist TEXT NOT NULL,
  area TEXT NOT NULL,
  objective TEXT NOT NULL,
  assertions_json TEXT,
  risk_level TEXT NOT NULL DEFAULT 'medium',
  materiality_json TEXT,
  status TEXT NOT NULL DEFAULT 'planned',
  order_index INTEGER NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workpapers (
  id TEXT PRIMARY KEY,
  procedure_id TEXT NOT NULL,
  task_id TEXT NOT NULL,
  version INTEGER NOT NULL,
  template_version TEXT NOT NULL DEFAULT 'procedure-v1',
  status TEXT NOT NULL DEFAULT 'draft',
  conclusion TEXT,
  prepared_by TEXT,
  reviewed_by TEXT,
  signed_off_by TEXT,
  signed_off_at TEXT,
  json_path TEXT,
  xlsx_path TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workpaper_sections (
  id TEXT PRIMARY KEY,
  workpaper_id TEXT NOT NULL,
  section_key TEXT NOT NULL,
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  "order" INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS procedure_results (
  id TEXT PRIMARY KEY,
  procedure_id TEXT NOT NULL,
  attempt INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL,
  summary TEXT,
  result_json TEXT NOT NULL,
  evidence_refs_json TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS evidence (
  id TEXT PRIMARY KEY,
  procedure_id TEXT NOT NULL,
  workpaper_id TEXT,
  kind TEXT NOT NULL,
  source TEXT NOT NULL,
  file_path TEXT,
  sha256 TEXT,
  description TEXT,
  obtained_at TEXT,
  metadata_json TEXT
);

CREATE TABLE IF NOT EXISTS sample_plans (
  id TEXT PRIMARY KEY,
  procedure_id TEXT NOT NULL,
  population_size INTEGER NOT NULL,
  population_amount REAL NOT NULL,
  method TEXT NOT NULL,
  seed TEXT NOT NULL,
  sample_size INTEGER NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sample_items (
  id TEXT PRIMARY KEY,
  sample_id TEXT NOT NULL,
  item_type TEXT NOT NULL,
  item_ref TEXT NOT NULL,
  amount REAL,
  selected_reason TEXT,
  result_status TEXT
);

CREATE TABLE IF NOT EXISTS exceptions (
  id TEXT PRIMARY KEY,
  procedure_id TEXT NOT NULL,
  workpaper_id TEXT,
  code TEXT NOT NULL,
  severity TEXT NOT NULL,
  amount REAL,
  description TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open',
  resolution TEXT,
  evidence_id TEXT,
  retryable INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS signoffs (
  id TEXT PRIMARY KEY,
  workpaper_id TEXT NOT NULL,
  role TEXT NOT NULL,
  actor TEXT NOT NULL,
  decision TEXT NOT NULL,
  comment TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS confirmation_requests (
  id TEXT PRIMARY KEY,
  procedure_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  item_ref TEXT NOT NULL,
  counterparty_name TEXT,
  book_balance REAL,
  status TEXT NOT NULL,
  sent_at TEXT,
  responded_at TEXT,
  confirmed_balance REAL,
  difference REAL,
  difference_reason TEXT,
  evidence_ref TEXT,
  payload_json TEXT
);

CREATE INDEX IF NOT EXISTS idx_audit_procedures_task ON audit_procedures(task_id, order_index);
CREATE INDEX IF NOT EXISTS idx_workpapers_task ON workpapers(task_id);
CREATE INDEX IF NOT EXISTS idx_workpapers_procedure ON workpapers(procedure_id, version);
CREATE INDEX IF NOT EXISTS idx_workpaper_sections_workpaper ON workpaper_sections(workpaper_id, "order");
CREATE INDEX IF NOT EXISTS idx_evidence_procedure ON evidence(procedure_id);
CREATE INDEX IF NOT EXISTS idx_exceptions_procedure ON exceptions(procedure_id);
CREATE INDEX IF NOT EXISTS idx_confirmation_requests_procedure ON confirmation_requests(procedure_id);
"""


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _json(value: Any) -> Any:
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return value


class Database:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.executescript(SCHEMA)
            self._migrate()
            self._conn.commit()

    def _table_columns(self, table: str) -> set[str]:
        rows = self._conn.execute(f'PRAGMA table_info("{table}")').fetchall()
        return {row["name"] for row in rows}

    def _ensure_column(self, table: str, column: str, definition: str) -> None:
        if column not in self._table_columns(table):
            self._conn.execute(f'ALTER TABLE "{table}" ADD COLUMN "{column}" {definition}')

    def _migrate(self) -> None:
        self._ensure_column("audit_engagements", "overall_materiality", "REAL")
        self._ensure_column("audit_engagements", "performance_materiality", "REAL")
        self._ensure_column("audit_engagements", "trivial_threshold", "REAL")
        self._ensure_column("audit_engagements", "materiality_basis", "TEXT")
        self._ensure_column("audit_tasks", "engine_version", "TEXT NOT NULL DEFAULT 'legacy'")
        self._ensure_column("citations", "procedure_id", "TEXT")
        self._ensure_column("findings", "procedure_id", "TEXT")
        self._ensure_column("findings", "workpaper_id", "TEXT")
        self._ensure_column("findings", "amount", "REAL")
        self._ensure_column("findings", "retryable", "INTEGER NOT NULL DEFAULT 0")
        self._ensure_column("subagent_results", "procedure_id", "TEXT")
        self._ensure_column("review_decisions", "scope", "TEXT NOT NULL DEFAULT 'task'")
        self._ensure_column("review_decisions", "procedure_id", "TEXT")
        self._conn.execute(
            "UPDATE audit_tasks SET engine_version = 'legacy' WHERE engine_version IS NULL"
        )

    @property
    def conn(self) -> sqlite3.Connection:
        return self._conn

    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self._conn.execute(sql, tuple(params))
            self._conn.commit()
            return cur

    def executemany(self, sql: str, rows: Iterable[Iterable[Any]]) -> None:
        with self._lock:
            self._conn.executemany(sql, rows)
            self._conn.commit()

    def fetchone(self, sql: str, params: Iterable[Any] = ()) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(sql, tuple(params)).fetchone()
        return dict(row) if row else None

    def fetchall(self, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(sql, tuple(params)).fetchall()
        return [dict(row) for row in rows]

    def insert(self, table: str, data: dict[str, Any]) -> None:
        clean = {key: _json(value) for key, value in data.items()}
        columns = ", ".join(f'"{key}"' for key in clean)
        placeholders = ", ".join("?" for _ in clean)
        self.execute(f'INSERT INTO "{table}" ({columns}) VALUES ({placeholders})', clean.values())

    def update(self, table: str, row_id: str, data: dict[str, Any], id_column: str = "id") -> None:
        clean = {key: _json(value) for key, value in data.items()}
        assignments = ", ".join(f'"{key}" = ?' for key in clean)
        self.execute(
            f'UPDATE "{table}" SET {assignments} WHERE "{id_column}" = ?',
            (*clean.values(), row_id),
        )

    def append_event(
        self,
        *,
        engagement_id: str | None,
        task_id: str | None,
        actor: str,
        event_type: str,
        payload: dict[str, Any] | None = None,
    ) -> int:
        event_id = new_id("evt")
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO audit_events (id, engagement_id, task_id, actor, event_type, payload_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    event_id,
                    engagement_id,
                    task_id,
                    actor,
                    event_type,
                    json.dumps(payload or {}, ensure_ascii=False),
                    utcnow(),
                ),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def list_events(self, task_id: str, after_rowid: int = 0) -> list[dict[str, Any]]:
        rows = self.fetchall(
            "SELECT rowid AS seq, * FROM audit_events WHERE task_id = ? AND rowid > ? ORDER BY rowid ASC",
            (task_id, after_rowid),
        )
        for row in rows:
            row["payload"] = json.loads(row.pop("payload_json") or "{}")
        return rows

    def close(self) -> None:
        with self._lock:
            self._conn.close()
