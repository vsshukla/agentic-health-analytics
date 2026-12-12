"""Read-only access to the analytics warehouse (SQLite here; swap for Snowflake/PostgreSQL)."""

import sqlite3
from contextlib import closing
from pathlib import Path

from .config import get_settings


def _path(db_path: Path | None = None) -> Path:
    return Path(db_path or get_settings().db_path)


def connect_readonly(db_path: Path | None = None) -> sqlite3.Connection:
    """Open the database read-only, so even a query that slips past the guardrails cannot change data."""
    path = _path(db_path)
    if not path.exists():
        raise FileNotFoundError(f"{path} not found. Run: uv run python data/seed.py")
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def list_tables(db_path: Path | None = None) -> list[str]:
    with closing(connect_readonly(db_path)) as conn:
        rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
    return [r[0] for r in rows]


def describe_schema(db_path: Path | None = None) -> str:
    """Compact schema with sample rows; this is the context the agents plan against."""
    parts = []
    with closing(connect_readonly(db_path)) as conn:
        for table in list_tables(db_path):
            cols = conn.execute(f"PRAGMA table_info({table})").fetchall()
            col_desc = ", ".join(f"{c[1]} {c[2]}" for c in cols)
            sample = conn.execute(f"SELECT * FROM {table} LIMIT 2").fetchall()
            parts.append(f"TABLE {table}({col_desc})\n  sample rows: {sample}")
    return "\n".join(parts)


def run_query(sql: str, db_path: Path | None = None) -> dict:
    with closing(connect_readonly(db_path)) as conn:
        cur = conn.execute(sql)
        columns = [d[0] for d in cur.description]
        rows = [list(r) for r in cur.fetchall()]
    return {"columns": columns, "rows": rows, "row_count": len(rows)}
