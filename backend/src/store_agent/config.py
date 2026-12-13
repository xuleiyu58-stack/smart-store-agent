"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BACKEND_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_ROOT.parent

# Load optional .env without ever overriding explicit process environment variables
load_dotenv(PROJECT_ROOT / ".env", override=False)
load_dotenv(BACKEND_ROOT / ".env", override=False)


def _resolve_sqlite_url(raw_url: str) -> str:
    if raw_url.startswith("sqlite:///./"):
        rel = raw_url[len("sqlite:///./") :]
        abs_path = (BACKEND_ROOT / rel).resolve()
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{abs_path.as_posix()}"
    if raw_url.startswith("sqlite:///") and raw_url != "sqlite:///:memory:":
        path_part = raw_url[len("sqlite:///") :]
        abs_path = Path(path_part)
        if not abs_path.is_absolute():
            abs_path = (BACKEND_ROOT / abs_path).resolve()
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{abs_path.as_posix()}"
    return raw_url


def _resolve_path(raw_path: str, base: Path) -> Path:
    p = Path(raw_path)
    if not p.is_absolute():
        p = (base / p).resolve()
    return p


@dataclass(slots=True)
class Settings:
    database_url: str = field(default_factory=lambda: _resolve_sqlite_url(
        os.getenv("DATABASE_URL", "sqlite:///./data/smart_store.db")
    ))
    redis_url: str = field(default_factory=lambda: os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0"))
    deepseek_api_key: str = field(default_factory=lambda: os.getenv("DEEPSEEK_API_KEY", "").strip())
    deepseek_base_url: str = field(
        default_factory=lambda: os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com").rstrip("/")
    )
    deepseek_model: str = field(default_factory=lambda: os.getenv("DEEPSEEK_MODEL", "deepseek-chat"))
    chroma_persist_dir: Path = field(
        default_factory=lambda: _resolve_path(
            os.getenv("CHROMA_PERSIST_DIR", "./data/chroma_data"), BACKEND_ROOT
        )
    )
    checkpoint_db_path: Path = field(
        default_factory=lambda: _resolve_path(
            os.getenv("CHECKPOINT_DB_PATH", "./data/checkpoints.sqlite"), BACKEND_ROOT
        )
    )
    eval_report_path: Path = field(
        default_factory=lambda: _resolve_path(
            os.getenv("EVAL_REPORT_PATH", "../eval/latest_report.json"), BACKEND_ROOT
        )
    )
    cors_origins: list[str] = field(
        default_factory=lambda: [
            origin.strip()
            for origin in os.getenv(
                "CORS_ORIGINS", "http://127.0.0.1:3000,http://localhost:3000"
            ).split(",")
            if origin.strip()
        ]
    )
    rate_limit_max_requests: int = field(
        default_factory=lambda: int(os.getenv("RATE_LIMIT_MAX_REQUESTS", "15"))
    )
    rate_limit_window_seconds: int = field(
        default_factory=lambda: int(os.getenv("RATE_LIMIT_WINDOW_SECONDS", "60"))
    )
    rag_score_threshold: float = field(
        default_factory=lambda: float(os.getenv("RAG_SCORE_THRESHOLD", "0.32"))
    )
    llm_timeout_seconds: float = field(
        default_factory=lambda: float(os.getenv("LLM_TIMEOUT_SECONDS", "30.0"))
    )

    @property
    def db_backend(self) -> str:
        lower = self.database_url.lower()
        if lower.startswith("mysql"):
            return "mysql"
        if lower.startswith("sqlite"):
            return "sqlite"
        if lower.startswith("postgresql") or lower.startswith("postgres"):
            return "postgresql"
        return lower.split(":", 1)[0]

    @property
    def llm_configured(self) -> bool:
        return bool(self.deepseek_api_key)


def load_settings() -> Settings:
    return Settings()
