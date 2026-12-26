"""Tests for reporter CSV formula safety, UTF-8 BOM, streaming MD, and Zero-Omission Check."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.db import init_db_by_kind
from app.reporter import (
    export_all_csvs,
    export_download_manager_md,
    sanitize_csv_cell,
    verify_zero_omission,
)


def test_csv_formula_injection_neutralized() -> None:
    assert sanitize_csv_cell("=CMD|' /C calc'!A0") == "'=CMD|' /C calc'!A0"
    assert sanitize_csv_cell("+SUM(A1:A2)") == "'+SUM(A1:A2)"
    assert sanitize_csv_cell("@malicious") == "'@malicious"
    assert sanitize_csv_cell("مسلسل عادي") == "مسلسل عادي"


def test_zero_omission_raises_on_one_row_mismatch() -> None:
    verify_zero_omission(10, 10, "ok_report")
    with pytest.raises(RuntimeError, match="Zero-Omission Check FAILED"):
        verify_zero_omission(10, 9, "dropped_one_row")


def test_export_all_csvs_and_markdown_batches(tmp_path: Path) -> None:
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
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'video')",
        (snap_id, r"\\Server\G", r"G:\=Bad\ep1.mp4", r"G:\=Bad", "ep1.mp4", ".mp4", 0, 100),
    )
    raw_id = conn.execute("SELECT id FROM raw_snapshot").fetchone()[0]
    conn.execute(
        "INSERT INTO health_checks(raw_file_id, check_tier, status, file_size_at, file_mtime_at) "
        "VALUES (?, 1, 'CORRUPT_ZERO_BYTE', 0, 100)",
        (raw_id,),
    )
    conn.execute(
        "INSERT INTO series(content_type, canonical_title, media_section) "
        "VALUES ('series', 'Attack on Titan', 'anime')"
    )
    sid = conn.execute("SELECT series_id FROM series").fetchone()[0]
    for ep in (8, 9, 10, 11, 12, 15):
        conn.execute(
            "INSERT INTO episodes(series_id, season_num, episode_num, is_present) "
            "VALUES (?, 2, ?, 0)",
            (sid, ep),
        )
    conn.commit()
    conn.close()

    csv_dir = tmp_path / "reports"
    csv_counts = export_all_csvs(db_path, csv_dir)
    assert set(csv_counts) == {
        "summary_report.csv",
        "missing_episodes.csv",
        "duplicates_report.csv",
        "web_needed.csv",
        "naming_issues.csv",
        "migration_plan_dry_run.csv",
    }
    assert csv_counts["missing_episodes.csv"] == 6
    assert csv_counts["web_needed.csv"] == 1

    # Verify UTF-8 BOM and formula neutralization.
    web_bytes = (csv_dir / "web_needed.csv").read_bytes()
    assert web_bytes.startswith(b"\xef\xbb\xbf")
    assert b"G:\\=Bad" in web_bytes

    md_stats = export_download_manager_md(db_path, csv_dir, batch_size=10)
    assert md_stats["episodes_expected"] == 6
    assert md_stats["episodes_written"] == 6
    assert md_stats["batch_count"] == 1

    batch_text = (csv_dir / "batch_01.md").read_text(encoding="utf-8")
    assert "S02E08–S02E12" in batch_text
    assert "S02E15" in batch_text
    assert (csv_dir / "INDEX.md").is_file()

    ckpt_path = csv_dir / "export_checkpoint.json"
    assert ckpt_path.stat().st_size < 200
    ckpt = json.loads(ckpt_path.read_text(encoding="utf-8"))
    assert ckpt["rows_written"] == 6
