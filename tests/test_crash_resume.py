"""Crash-resume, WAL, immutability, and partial-index tests (Task 1.1)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.db import (
    claim_next_task,
    enqueue_task,
    init_db_by_kind,
    integrity_check,
    mark_task_done,
    mark_task_failed,
    open_db,
    recover_stale_tasks,
    wal_checkpoint,
)


def test_wal_pragmas_and_integrity(tmp_path: Path) -> None:
    db_path = tmp_path / "istiraha.db"
    conn = init_db_by_kind(db_path, "istiraha")
    assert conn.execute("PRAGMA journal_mode;").fetchone()[0].lower() == "wal"
    assert conn.execute("PRAGMA synchronous;").fetchone()[0] == 2  # FULL
    assert conn.execute("PRAGMA foreign_keys;").fetchone()[0] == 1
    assert conn.execute("PRAGMA cache_size;").fetchone()[0] == -16384
    ok, detail = integrity_check(conn)
    assert ok, detail
    wal_checkpoint(conn)
    conn.close()


def test_raw_snapshot_is_immutable(tmp_path: Path) -> None:
    db_path = tmp_path / "istiraha.db"
    conn = init_db_by_kind(db_path, "istiraha")
    conn.execute(
        "INSERT INTO snapshots(server_label, source_file, taken_at) VALUES (?, ?, ?)",
        (r"\\Server\G", "Server G.html", "2026-12-26T00:00:00Z"),
    )
    snap_id = conn.execute("SELECT snapshot_id FROM snapshots").fetchone()[0]
    conn.execute(
        "INSERT INTO raw_snapshot(snapshot_id, server_label, full_path, parent_path, "
        "file_name, ext, size_bytes, mtime_unix, category) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (snap_id, r"\\Server\G", r"G:\Show\1.mp4", r"G:\Show", "1.mp4", ".mp4", 1024, 100, "video"),
    )
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        conn.execute("UPDATE raw_snapshot SET file_name = '2.mp4'")
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        conn.execute("DELETE FROM raw_snapshot")
    conn.close()


def test_partial_unique_indexes_and_readonly_mode(tmp_path: Path) -> None:
    db_path = tmp_path / "istiraha.db"
    conn = init_db_by_kind(db_path, "istiraha")
    conn.execute(
        "INSERT INTO series(content_type, canonical_title, tmdb_id) VALUES ('series', 'A', 100)"
    )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO series(content_type, canonical_title, tmdb_id) VALUES ('series', 'B', 100)"
        )
    # Multiple rows with NULL tmdb_id are allowed.
    conn.execute(
        "INSERT INTO series(content_type, canonical_title, tmdb_id) VALUES ('series', 'C', NULL)"
    )
    conn.execute(
        "INSERT INTO series(content_type, canonical_title, tmdb_id) VALUES ('series', 'D', NULL)"
    )
    conn.close()

    ro_conn = open_db(db_path, readonly=True)
    count = ro_conn.execute("SELECT COUNT(*) FROM series").fetchone()[0]
    assert count == 3
    with pytest.raises(sqlite3.OperationalError):
        ro_conn.execute(
            "INSERT INTO series(content_type, canonical_title) VALUES ('series', 'Blocked')"
        )
    ro_conn.close()


def test_crash_resume_recovers_in_progress_tasks(tmp_path: Path) -> None:
    db_path = tmp_path / "istiraha.db"
    conn = init_db_by_kind(db_path, "istiraha")
    t1 = enqueue_task(conn, "match", "series:1")
    t2 = enqueue_task(conn, "match", "series:2")
    claimed1 = claim_next_task(conn, "match")
    assert claimed1 == (t1, "series:1")
    mark_task_done(conn, t1)

    claimed2 = claim_next_task(conn, "match")
    assert claimed2 == (t2, "series:2")
    # Simulate crash/power cut by closing without marking t2 done.
    conn.close()

    conn2 = open_db(db_path, readonly=False)
    recovered = recover_stale_tasks(conn2, "match")
    assert recovered == 1

    reclaimed = claim_next_task(conn2, "match")
    assert reclaimed == (t2, "series:2")
    mark_task_failed(conn2, t2, "network timeout")
    row = conn2.execute("SELECT status, attempts, last_error FROM tasks WHERE task_id = ?", (t2,))
    info = row.fetchone()
    assert info["status"] == "FAILED"
    assert info["attempts"] == 2
    assert info["last_error"] == "network timeout"
    conn2.close()
