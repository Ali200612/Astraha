"""Read-only report generator: 6 CSVs, streaming Markdown batches, and Zero-Omission Check."""

from __future__ import annotations

import csv
import json
import os
import sqlite3
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.db import open_db

_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def sanitize_csv_cell(value: Any) -> str:
    """Neutralize Excel CSV formula injection while preserving normal text."""
    text = "" if value is None else str(value)
    if text and text[0] in _CSV_FORMULA_PREFIXES:
        return "'" + text
    return text


def verify_zero_omission(expected_count: int, written_count: int, report_name: str) -> None:
    """Fail loudly if the exported row/episode count differs from SQLite by even 1."""
    if expected_count != written_count:
        raise RuntimeError(
            f"Zero-Omission Check FAILED for {report_name}: "
            f"expected={expected_count}, written={written_count}, "
            f"diff={written_count - expected_count}"
        )


def _write_checkpoint_atomic(
    checkpoint_path: Path,
    *,
    last_series_id: int,
    rows_written: int,
    current_batch_file: str,
) -> None:
    """Atomically write a compact (<200B) export checkpoint JSON file."""
    payload = {
        "last_series_id": last_series_id,
        "rows_written": rows_written,
        "current_batch_file": current_batch_file,
    }
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    tmp_path = checkpoint_path.with_suffix(".json.tmp")
    with open(tmp_path, "wb") as fh:
        fh.write(raw)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp_path, checkpoint_path)


def _write_csv_from_query(
    conn: sqlite3.Connection,
    csv_path: Path,
    headers: list[str],
    query: str,
    params: tuple[Any, ...] = (),
) -> int:
    cursor = conn.execute(query, params)
    written = 0
    tmp_path = csv_path.with_suffix(".csv.tmp")
    with open(tmp_path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(headers)
        while True:
            rows = cursor.fetchmany(500)
            if not rows:
                break
            for row in rows:
                writer.writerow([sanitize_csv_cell(val) for val in row])
                written += 1
    os.replace(tmp_path, csv_path)
    return written


def export_all_csvs(db_path: Path, out_dir: Path) -> dict[str, int]:
    """Export all 6 mandatory CSV reports strictly using read-only SQLite URI mode."""
    out_dir.mkdir(parents=True, exist_ok=True)
    conn = open_db(db_path, readonly=True)
    counts: dict[str, int] = {}
    try:
        counts["summary_report.csv"] = _write_csv_from_query(
            conn,
            out_dir / "summary_report.csv",
            ["server_label", "category", "file_count", "total_bytes"],
            "SELECT server_label, category, COUNT(*), COALESCE(SUM(size_bytes), 0) "
            "FROM raw_snapshot WHERE is_system_dir = 0 "
            "GROUP BY server_label, category ORDER BY server_label, category",
        )
        expected_summary = conn.execute(
            "SELECT COUNT(*) FROM ("
            "SELECT 1 FROM raw_snapshot WHERE is_system_dir = 0 GROUP BY server_label, category"
            ")"
        ).fetchone()[0]
        verify_zero_omission(
            int(expected_summary), counts["summary_report.csv"], "summary_report.csv"
        )

        counts["missing_episodes.csv"] = _write_csv_from_query(
            conn,
            out_dir / "missing_episodes.csv",
            [
                "series_id",
                "canonical_title",
                "media_section",
                "season_num",
                "episode_num",
                "title",
                "air_date",
            ],
            "SELECT s.series_id, s.canonical_title, s.media_section, e.season_num, "
            "e.episode_num, e.title, e.air_date "
            "FROM episodes e JOIN series s ON s.series_id = e.series_id "
            "WHERE e.is_present = 0 "
            "ORDER BY s.canonical_title, e.season_num, e.episode_num",
        )
        expected_missing = conn.execute(
            "SELECT COUNT(*) FROM episodes WHERE is_present = 0"
        ).fetchone()[0]
        verify_zero_omission(
            int(expected_missing), counts["missing_episodes.csv"], "missing_episodes.csv"
        )

        counts["duplicates_report.csv"] = _write_csv_from_query(
            conn,
            out_dir / "duplicates_report.csv",
            [
                "dup_id",
                "group_key",
                "dup_type",
                "file_path",
                "size_bytes",
                "keep_candidate",
                "reason",
            ],
            "SELECT dup_id, group_key, dup_type, file_path, size_bytes, keep_candidate, reason "
            "FROM duplicates ORDER BY group_key, keep_candidate DESC, dup_id",
        )
        expected_dups = conn.execute("SELECT COUNT(*) FROM duplicates").fetchone()[0]
        verify_zero_omission(
            int(expected_dups), counts["duplicates_report.csv"], "duplicates_report.csv"
        )

        counts["web_needed.csv"] = _write_csv_from_query(
            conn,
            out_dir / "web_needed.csv",
            ["raw_file_id", "check_tier", "status", "file_path", "size_bytes", "error_detail"],
            "SELECT h.raw_file_id, h.check_tier, h.status, r.full_path, r.size_bytes, "
            "h.error_detail "
            "FROM health_checks h JOIN raw_snapshot r ON r.id = h.raw_file_id "
            "WHERE h.status != 'OK' ORDER BY h.status, r.full_path",
        )
        expected_web = conn.execute(
            "SELECT COUNT(*) FROM health_checks WHERE status != 'OK'"
        ).fetchone()[0]
        verify_zero_omission(int(expected_web), counts["web_needed.csv"], "web_needed.csv")

        counts["naming_issues.csv"] = _write_csv_from_query(
            conn,
            out_dir / "naming_issues.csv",
            ["issue_id", "server_label", "issue_type", "severity", "path", "suggested_fix"],
            "SELECT issue_id, server_label, issue_type, severity, path, suggested_fix "
            "FROM naming_issues ORDER BY severity, issue_type, issue_id",
        )
        expected_naming = conn.execute("SELECT COUNT(*) FROM naming_issues").fetchone()[0]
        verify_zero_omission(
            int(expected_naming), counts["naming_issues.csv"], "naming_issues.csv"
        )

        counts["migration_plan_dry_run.csv"] = _write_csv_from_query(
            conn,
            out_dir / "migration_plan_dry_run.csv",
            [
                "plan_id",
                "batch_id",
                "action",
                "old_path",
                "target_drive",
                "proposed_path",
                "size_bytes",
                "reason",
                "approved",
                "exec_status",
            ],
            "SELECT plan_id, batch_id, action, old_path, target_drive, proposed_path, "
            "size_bytes, reason, approved, exec_status FROM migration_plan ORDER BY plan_id",
        )
        expected_plan = conn.execute("SELECT COUNT(*) FROM migration_plan").fetchone()[0]
        verify_zero_omission(
            int(expected_plan), counts["migration_plan_dry_run.csv"], "migration_plan_dry_run.csv"
        )
    finally:
        conn.close()
    return counts


def _compress_episode_ranges(episodes: list[tuple[int, int]]) -> tuple[list[str], int]:
    """Compress (season, episode) tuples into compact labels and return (labels, expanded_count)."""
    if not episodes:
        return [], 0
    by_season: dict[int, list[int]] = defaultdict(list)
    for season, ep in sorted(set(episodes)):
        by_season[season].append(ep)

    labels: list[str] = []
    expanded_count = 0
    for season in sorted(by_season):
        nums = sorted(by_season[season])
        start = nums[0]
        prev = nums[0]
        for n in nums[1:]:
            if n == prev + 1:
                prev = n
            else:
                if start == prev:
                    labels.append(f"S{season:02d}E{start:02d}")
                    expanded_count += 1
                else:
                    labels.append(f"S{season:02d}E{start:02d}–S{season:02d}E{prev:02d}")
                    expanded_count += prev - start + 1
                start = n
                prev = n
        if start == prev:
            labels.append(f"S{season:02d}E{start:02d}")
            expanded_count += 1
        else:
            labels.append(f"S{season:02d}E{start:02d}–S{season:02d}E{prev:02d}")
            expanded_count += prev - start + 1
    return labels, expanded_count


def export_download_manager_md(
    db_path: Path,
    out_dir: Path,
    batch_size: int = 100,
) -> dict[str, int]:
    """Stream missing episodes into Markdown batches + INDEX.md with Zero-Omission verification."""
    out_dir.mkdir(parents=True, exist_ok=True)
    batch_size = max(1, batch_size)
    checkpoint_path = out_dir / "export_checkpoint.json"
    conn = open_db(db_path, readonly=True)
    try:
        expected_episodes = int(
            conn.execute(
                "SELECT COUNT(DISTINCT series_id || ':' || season_num || ':' || episode_num) "
                "FROM episodes WHERE is_present = 0"
            ).fetchone()[0]
        )
        cursor = conn.execute(
            "SELECT s.series_id, s.canonical_title, s.media_section, e.season_num, e.episode_num "
            "FROM episodes e JOIN series s ON s.series_id = e.series_id "
            "WHERE e.is_present = 0 "
            "ORDER BY s.series_id, e.season_num, e.episode_num"
        )

        grouped: list[tuple[int, str, str, list[tuple[int, int]]]] = []
        cur_sid: int | None = None
        cur_title = ""
        cur_section = ""
        cur_eps: list[tuple[int, int]] = []

        while True:
            rows = cursor.fetchmany(500)
            if not rows:
                break
            for row in rows:
                sid = int(row["series_id"])
                if cur_sid is not None and sid != cur_sid:
                    grouped.append((cur_sid, cur_title, cur_section, cur_eps))
                    cur_eps = []
                cur_sid = sid
                cur_title = str(row["canonical_title"])
                cur_section = str(row["media_section"] or "other")
                cur_eps.append((int(row["season_num"]), int(row["episode_num"])))

        if cur_sid is not None and cur_eps:
            grouped.append((cur_sid, cur_title, cur_section, cur_eps))

        written_episodes = 0
        batch_files: list[str] = []
        last_sid = 0

        for idx in range(0, len(grouped), batch_size):
            chunk = grouped[idx : idx + batch_size]
            batch_num = (idx // batch_size) + 1
            batch_name = f"batch_{batch_num:02d}.md"
            batch_path = out_dir / batch_name
            lines: list[str] = [
                f"# تقرير النواقص — الدفعة {batch_num:02d}",
                "",
                "| ID | العنوان | القسم | الحلقات الناقصة | العدد |",
                "| ---: | :--- | :--- | :--- | ---: |",
            ]
            for sid, title, section, eps in chunk:
                labels, expanded = _compress_episode_ranges(eps)
                written_episodes += expanded
                last_sid = sid
                range_text = ", ".join(labels)
                lines.append(f"| {sid} | {title} | {section} | {range_text} | {expanded} |")
            lines.append("")
            batch_path.write_text("\n".join(lines), encoding="utf-8")
            batch_files.append(batch_name)
            _write_checkpoint_atomic(
                checkpoint_path,
                last_series_id=last_sid,
                rows_written=written_episodes,
                current_batch_file=batch_name,
            )

        if not batch_files:
            _write_checkpoint_atomic(
                checkpoint_path,
                last_series_id=0,
                rows_written=0,
                current_batch_file="INDEX.md",
            )

        verify_zero_omission(expected_episodes, written_episodes, "download_manager_report.md")

        index_lines = [
            "# فهرس تقارير مدير التنزيلات (Download Manager Index)",
            "",
            f"- **تاريخ التوليد (UTC):** {datetime.now(UTC).isoformat()}",
            f"- **إجمالي المسلسلات الناقصة:** {len(grouped)}",
            f"- **إجمالي الحلقات الناقصة (مفكوكة):** {written_episodes}",
            f"- **عدد ملفات الدفعات:** {len(batch_files)}",
            "",
            "## ملفات الدفعات",
        ]
        for bname in batch_files:
            index_lines.append(f"- [{bname}]({bname})")
        index_lines.append("")
        (out_dir / "INDEX.md").write_text("\n".join(index_lines), encoding="utf-8")

        return {
            "series_count": len(grouped),
            "episodes_expected": expected_episodes,
            "episodes_written": written_episodes,
            "batch_count": len(batch_files),
        }
    finally:
        conn.close()


__all__ = [
    "export_all_csvs",
    "export_download_manager_md",
    "sanitize_csv_cell",
    "verify_zero_omission",
]
