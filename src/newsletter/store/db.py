"""Postgres connection helpers and SQL migration runner."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

from newsletter.config import get_settings

logger = logging.getLogger(__name__)

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def _require_database_url(database_url: str | None = None) -> str:
    url = database_url or get_settings().database_url
    if not url:
        raise RuntimeError(
            "DATABASE_URL is not set. Use your Supabase Session Pooler connection string in .env."
        )
    return url


@contextmanager
def get_connection(database_url: str | None = None) -> Iterator[psycopg.Connection[dict[str, Any]]]:
    """Open a short-lived Postgres connection using dict rows."""
    url = _require_database_url(database_url)
    with psycopg.connect(url, row_factory=dict_row, autocommit=False) as conn:
        yield conn


def run_migrations(database_url: str | None = None, migrations_dir: Path | None = None) -> list[str]:
    """Apply pending SQL migrations in lexical order and record them."""
    target_dir = migrations_dir or MIGRATIONS_DIR
    sql_files = sorted(target_dir.glob("*.sql"))
    applied: list[str] = []

    with get_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    filename TEXT PRIMARY KEY,
                    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            cur.execute("SELECT filename FROM schema_migrations")
            done = {row["filename"] for row in cur.fetchall()}

            for path in sql_files:
                if path.name in done:
                    continue
                logger.info("Applying migration %s", path.name)
                cur.execute(path.read_text(encoding="utf-8"))
                cur.execute("INSERT INTO schema_migrations (filename) VALUES (%s)", (path.name,))
                applied.append(path.name)

        conn.commit()

    return applied
