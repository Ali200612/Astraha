"""Crash-resilient SQLite WAL connection factory and task queue (AGENTS.md Rule 6)."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

from app.constants import SCHEMA_VERSION
from app.schema import init_global_cache_db, init_istiraha_db, init_unresolved_db


def _build_ro_uri(db_path: Path) -> str:
    """Build a SQLite read-only file URI safe for Arabic/spaced paths."""
    resolved = db_path.resolve().as_posix()
    encoded = quote(resolved, safe="/:")
    return f"file:{encoded}?mode=ro"


def open_db(db_path: Path, readonly: bool = False) -> sqlite3.Connection:
    """Open a SQLite connection configured with mandatory WAL, FULL sync, and 16MB cache."""
    if readonly:
        if not db_path.is_file():
            raise FileNotFoundError(f"Database file not found for read-only open: {db_path}")
        conn = sqlite3.connect(_build_ro_uri(db_path), uri=True, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA busy_timeout = 10000;")
        conn.execute("PRAGMA cache_size = -16384;")
        conn.execute("PRAGMA query_only = ON;")
        return conn

    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=10.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = FULL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 10000;")
    conn.execute("PRAGMA cache_size = -16384;")
    return conn


def init_db_by_kind(db_path: Path, kind: str = "istiraha") -> sqlite3.Connection:
    """Open a writable database and initialize the schema for istiraha, unresolved, or cache."""
    conn = open_db(db_path, readonly=False)
    if kind == "istiraha":
        init_istiraha_db(conn, schema_version=SCHEMA_VERSION)
    elif kind == "unresolved":
        init_unresolved_db(conn)
    elif kind == "cache":
        init_global_cache_db(conn)
    else:
        conn.close()
        raise ValueError(f"Unknown database kind: {kind!r}")
    return conn


def wal_checkpoint(conn: sqlite3.Connection) -> None:
    """Flush and truncate the WAL journal to prevent unbounded -wal growth."""
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")


def integrity_check(conn: sqlite3.Connection) -> tuple[bool, str]:
    """Run PRAGMA integrity_check and return (ok, detail)."""
    row = conn.execute("PRAGMA integrity_check;").fetchone()
    detail = str(row[0]) if row is not None else "empty"
    return (detail.lower() == "ok", detail)


def clock_sanity_check(min_year: int = 2024) -> tuple[bool, str]:
    """Check that the system UTC clock is not reset to a bogus CMOS year."""
    now = datetime.now(UTC)
    if now.year < min_year:
        return (False, f"System UTC clock looks wrong: {now.isoformat()}")
    return (True, now.isoformat())


def enqueue_task(conn: sqlite3.Connection, job_type: str, payload_ref: str) -> int:
    """Insert a PENDING task into the WAL job queue and return its task_id."""
    cursor = conn.execute(
        "INSERT INTO tasks(job_type, payload_ref, status, attempts, updated_at) "
        "VALUES (?, ?, 'PENDING', 0, datetime('now'))",
        (job_type, payload_ref),
    )
    if not conn.in_transaction:
        conn.commit()
    return int(cursor.lastrowid or 0)


def claim_next_task(conn: sqlite3.Connection, job_type: str) -> tuple[int, str] | None:
    """Atomically claim the next PENDING task using BEGIN IMMEDIATE to prevent races."""
    started_tx = False
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
        started_tx = True
    try:
        row = conn.execute(
            "SELECT task_id, payload_ref FROM tasks "
            "WHERE job_type = ? AND status = 'PENDING' "
            "ORDER BY task_id ASC LIMIT 1",
            (job_type,),
        ).fetchone()
        if row is None:
            if started_tx:
                conn.execute("COMMIT")
            return None
        task_id = int(row["task_id"])
        payload_ref = str(row["payload_ref"])
        conn.execute(
            "UPDATE tasks SET status = 'IN_PROGRESS', attempts = attempts + 1, "
            "updated_at = datetime('now') WHERE task_id = ?",
            (task_id,),
        )
        if started_tx:
            conn.execute("COMMIT")
        return (task_id, payload_ref)
    except Exception:
        if started_tx and conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def mark_task_done(conn: sqlite3.Connection, task_id: int) -> None:
    """Mark a task as DONE."""
    conn.execute(
        "UPDATE tasks SET status = 'DONE', last_error = NULL, updated_at = datetime('now') "
        "WHERE task_id = ?",
        (task_id,),
    )
    if not conn.in_transaction:
        conn.commit()


def mark_task_failed(conn: sqlite3.Connection, task_id: int, error: str) -> None:
    """Mark a task as FAILED and record the error message."""
    conn.execute(
        "UPDATE tasks SET status = 'FAILED', last_error = ?, updated_at = datetime('now') "
        "WHERE task_id = ?",
        (error, task_id),
    )
    if not conn.in_transaction:
        conn.commit()


def recover_stale_tasks(conn: sqlite3.Connection, job_type: str) -> int:
    """Reset IN_PROGRESS tasks back to PENDING after a crash/power loss."""
    cursor = conn.execute(
        "UPDATE tasks SET status = 'PENDING', updated_at = datetime('now') "
        "WHERE job_type = ? AND status = 'IN_PROGRESS'",
        (job_type,),
    )
    if not conn.in_transaction:
        conn.commit()
    return int(cursor.rowcount)


__all__ = [
    "claim_next_task",
    "clock_sanity_check",
    "enqueue_task",
    "init_db_by_kind",
    "integrity_check",
    "mark_task_done",
    "mark_task_failed",
    "open_db",
    "recover_stale_tasks",
    "wal_checkpoint",
]
