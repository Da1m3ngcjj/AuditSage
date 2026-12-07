from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    app_name: str = "AuditSage"
    env: str = field(default_factory=lambda: os.getenv("AUDITSAGE_ENV", "development"))
    data_dir: Path = field(default_factory=lambda: Path(os.getenv("AUDITSAGE_DATA_DIR", str(BASE_DIR / "data"))).resolve())
    ollama_url: str = field(default_factory=lambda: os.getenv("AUDITSAGE_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/"))
    model: str = field(default_factory=lambda: os.getenv("AUDITSAGE_MODEL", "qwen3:14b"))
    fallback_model: str = field(default_factory=lambda: os.getenv("AUDITSAGE_FALLBACK_MODEL", "qwen3:8b"))
    llm_mode: str = field(default_factory=lambda: os.getenv("AUDITSAGE_LLM", "ollama").lower())
    embedding_mode: str = field(default_factory=lambda: os.getenv("AUDITSAGE_EMBEDDING", "hash").lower())
    rerank_mode: str = field(default_factory=lambda: os.getenv("AUDITSAGE_RERANK", "none").lower())
    seed_engagement: bool = field(default_factory=lambda: _env_bool("AUDITSAGE_SEED_ENGAGEMENT", True))
    default_engagement_id: str = "eng_huaxin_2025"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "auditsage.db"

    @property
    def standards_path(self) -> Path:
        return self.data_dir / "standards" / "chunks.json"

    @property
    def templates_dir(self) -> Path:
        return self.data_dir / "templates"

    @property
    def lance_path(self) -> Path:
        return self.data_dir / "lance"

    @property
    def mock_state_path(self) -> Path:
        return self.data_dir / "mock" / "bank_state.json"

    @property
    def fixtures_path(self) -> Path:
        return self.data_dir / "fixtures" / "bank_mock.json"

    @property
    def engagement_dir(self) -> Path:
        return self.data_dir / "engagements" / self.default_engagement_id

    @property
    def frontend_dist(self) -> Path:
        return BASE_DIR / "frontend" / "dist"

    def ensure_dirs(self) -> None:
        for path in (
            self.data_dir,
            self.data_dir / "standards",
            self.data_dir / "mock",
            self.data_dir / "fixtures",
            self.data_dir / "templates",
            self.engagement_dir / "documents",
            self.engagement_dir / "parsed",
            self.engagement_dir / "outputs",
            self.engagement_dir / "runs",
            self.engagement_dir / "mock",
            self.lance_path,
        ):
            path.mkdir(parents=True, exist_ok=True)


settings = Settings()
