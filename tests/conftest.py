from __future__ import annotations

from pathlib import Path

import pytest

from app.config import Settings
from app.db import Database
from app.mcp_client import reset_bank_mock
from app.services.bootstrap import seed_all


@pytest.fixture
def environment(tmp_path: Path):
    settings = Settings(data_dir=tmp_path, llm_mode="fake")
    settings.ensure_dirs()
    db = Database(settings.db_path)
    seed_all(db, settings)
    reset_bank_mock(data_dir=settings.data_dir)
    yield settings, db
    db.close()
