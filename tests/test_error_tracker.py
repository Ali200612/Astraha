"""Unit tests for app/error_tracker.py (Task 1.1b)."""

from __future__ import annotations

from pathlib import Path

from app.db import init_db_by_kind
from app.error_tracker import list_errors, record_error, resolve_error, summarize_errors


def test_dedup_resolve_and_reopen_clears_note(tmp_path: Path) -> None:
    conn = init_db_by_kind(tmp_path / "istiraha.db", "istiraha")
    err1 = record_error(
        conn,
        module="executor",
        error_code="PERMISSION_DENIED",
        message="Locked by client",
        severity="WARNING",
        batch_id="B001",
        target_path=r"F:\Show\1.mp4",
        drive_label="F:",
    )
    err2 = record_error(
        conn,
        module="executor",
        error_code="PERMISSION_DENIED",
        message="Still locked by client",
        severity="ERROR",
        batch_id="B001",
        target_path=r"f:\show\1.mp4",
        drive_label="f:",
    )
    assert err1 == err2

    items = list_errors(conn, status="OPEN", batch_id="B001")
    assert len(items) == 1
    assert items[0]["occurrence_count"] == 2
    assert items[0]["severity"] == "ERROR"

    assert resolve_error(conn, err1, note="Closed VLC player")
    resolved = list_errors(conn, status="RESOLVED")
    assert len(resolved) == 1
    assert resolved[0]["resolved_at"] is not None
    assert resolved[0]["resolution_note"] == "Closed VLC player"

    # Reopening must clear BOTH resolved_at AND resolution_note.
    reopened_id = record_error(
        conn,
        module="executor",
        error_code="PERMISSION_DENIED",
        message="Locked again",
        batch_id="B001",
        target_path=r"F:\Show\1.mp4",
        drive_label="F:",
    )
    assert reopened_id == err1
    open_items = list_errors(conn, status="OPEN")
    assert len(open_items) == 1
    assert open_items[0]["resolved_at"] is None
    assert open_items[0]["resolution_note"] is None
    assert open_items[0]["occurrence_count"] == 3

    summary = summarize_errors(conn, batch_id="B001")
    assert summary["OPEN"] == 1
    assert summary["RESOLVED"] == 0
    assert summary["TOTAL"] == 1
    conn.close()


def test_auto_commit_false_batch_support(tmp_path: Path) -> None:
    conn = init_db_by_kind(tmp_path / "istiraha.db", "istiraha")
    conn.execute("BEGIN")
    for idx in range(5):
        record_error(
            conn,
            module="preflight",
            error_code="DISK_FULL",
            message=f"Target {idx} lacks space",
            target_path=f"Z:\\drive{idx}",
            auto_commit=False,
        )
    conn.execute("COMMIT")
    assert summarize_errors(conn)["TOTAL"] == 5
    conn.close()
