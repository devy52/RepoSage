"""Database Session and Engine Management.

Purpose:
    Provides engine configuration, connection pooling, and session factories
    for synchronous and asynchronous PostgreSQL interactions.

Architecture Fit:
    Located in `db/session.py`. Used by FastAPI dependency injection,
    CLI ingestion scripts, model router cache, and evaluation runners.
"""

import os
from collections.abc import Generator
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

# Default fallback database URL and fast-fail TCP connection timeout
DEFAULT_DATABASE_URL = "postgresql+psycopg://postgres:postgres@localhost:5432/reposage"
DEFAULT_DB_CONNECT_TIMEOUT_SECONDS: int = 2


def get_database_url() -> str:
    """Resolve database URL from environment or config.yaml."""
    if env_url := os.getenv("DATABASE_URL"):
        return env_url

    config_path = Path(__file__).resolve().parent.parent / "config.yaml"
    if config_path.exists():
        try:
            with open(config_path, encoding="utf-8") as f:
                cfg: dict[str, Any] = yaml.safe_load(f) or {}
                if db_url := cfg.get("database", {}).get("url"):
                    return str(db_url)
        except Exception:
            pass

    return DEFAULT_DATABASE_URL


# Synchronous engine for migrations, CLI scripts, and synchronous repositories
DATABASE_URL: str = get_database_url()
_CONNECT_ARGS: dict[str, Any] = (
    {"connect_timeout": DEFAULT_DB_CONNECT_TIMEOUT_SECONDS}
    if DATABASE_URL.startswith("postgresql")
    else {}
)
engine = create_engine(
    DATABASE_URL,
    pool_size=10,
    max_overflow=20,
    pool_pre_ping=True,
    connect_args=_CONNECT_ARGS,
    echo=False,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db() -> Generator[Session, None, None]:
    """Provide a transactional database session scope."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
