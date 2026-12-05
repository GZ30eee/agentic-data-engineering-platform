"""Central configuration. Everything is driven by environment variables so the same
code runs on a laptop (SQLite, no Docker) and in docker-compose (PostgreSQL, MinIO...)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    database_url: str
    data_dir: Path
    ollama_url: str
    ollama_model: str
    llm_enabled: bool
    llm_timeout: int
    auto_approve_low_risk: bool
    low_risk_threshold_pct: float
    dayfirst: bool
    max_retry_attempts: int
    minio_endpoint: str
    minio_access_key: str
    minio_secret_key: str
    minio_secure: bool
    notify_webhook_url: str

    @property
    def incoming_dir(self) -> Path:
        return self.data_dir / "incoming"

    @property
    def archive_dir(self) -> Path:
        return self.data_dir / "archive"

    @property
    def rejected_dir(self) -> Path:
        return self.data_dir / "rejected"

    @property
    def processed_dir(self) -> Path:
        return self.data_dir / "processed"


def get_settings() -> Settings:
    """Read settings fresh each call (cheap) so tests can monkeypatch the environment."""
    data_dir = Path(os.getenv("DATA_DIR", str(ROOT / "data"))).resolve()
    return Settings(
        database_url=os.getenv("DATABASE_URL", f"sqlite:///{data_dir / 'warehouse.db'}"),
        data_dir=data_dir,
        ollama_url=os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/"),
        ollama_model=os.getenv("OLLAMA_MODEL", "llama3.2:3b"),
        llm_enabled=_env_bool("LLM_ENABLED", True),
        llm_timeout=int(os.getenv("LLM_TIMEOUT", "120")),
        auto_approve_low_risk=_env_bool("AUTO_APPROVE_LOW_RISK", False),
        low_risk_threshold_pct=float(os.getenv("LOW_RISK_THRESHOLD_PCT", "5")),
        dayfirst=_env_bool("DATE_DAYFIRST", True),
        max_retry_attempts=int(os.getenv("MAX_RETRY_ATTEMPTS", "3")),
        minio_endpoint=os.getenv("MINIO_ENDPOINT", ""),
        minio_access_key=os.getenv("MINIO_ACCESS_KEY", "minioadmin"),
        minio_secret_key=os.getenv("MINIO_SECRET_KEY", "minioadmin"),
        minio_secure=_env_bool("MINIO_SECURE", False),
        notify_webhook_url=os.getenv("NOTIFY_WEBHOOK_URL", ""),
    )


def ensure_dirs() -> Settings:
    s = get_settings()
    for d in (s.data_dir, s.incoming_dir, s.archive_dir, s.rejected_dir, s.processed_dir):
        d.mkdir(parents=True, exist_ok=True)
    return s
