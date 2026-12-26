"""Central error event tracking over error_events inside istiraha.db (CONTRACTS.md)."""

from __future__ import annotations

import hashlib
import sqlite3
from typing import Any

from app.constants import ERROR_SEVERITIES, ERROR_STATUSES


def _make_fingerprint(
    module: str,
    error_code: str,
    batch_id: str | None,
    target_path: str | None,
    drive_label: str | None,
) -> str:
    """Compute a deterministic fingerprint for deduplicating recurring error events."""
    raw = "|".join(
        [
            module.strip().lower(),
            error_code.strip().upper(),
            (batch_id or "").strip(),
            (target_path or "").strip().casefold(),
            (drive_label or "").strip().casefold(),
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def record_error(
    conn: sqlite3.Connection,
    *,
    module: str,
    error_code: str,
    message: str,
    severity: str = "ERROR",
    batch_id: str | None = None,
    target_path: str | None = None,
    drive_label: str | None = None,
    suggested_action: str | None = None,
    auto_commit: bool = True,
) -> int:
    """Record or deduplicate an error event. Reopening RESOLVED clears resolved_at & note."""
    sev = severity.strip().upper()
    if sev not in ERROR_SEVERITIES:
        raise ValueError(f"Invalid severity {severity!r}; expected one of {ERROR_SEVERITIES}")

    action = (suggested_action or "Inspect logs and resolve the underlying cause").strip()
    fp = _make_fingerprint(module, error_code, batch_id, target_path, drive_label)

    existing = conn.execute(
        "SELECT error_id, status FROM error_events WHERE fingerprint = ?",
        (fp,),
    ).fetchone()

    if existing is not None:
        error_id = int(existing["error_id"])
        status = str(existing["status"])
        if status == "RESOLVED":
            conn.execute(
                "UPDATE error_events "
                "SET status = 'OPEN', resolved_at = NULL, resolution_note = NULL, "
                "occurrence_count = occurrence_count + 1, message = ?, severity = ?, "
                "suggested_action = ?, last_seen_at = datetime('now') "
                "WHERE error_id = ?",
                (message, sev, action, error_id),
            )
        else:
            conn.execute(
                "UPDATE error_events "
                "SET occurrence_count = occurrence_count + 1, message = ?, severity = ?, "
                "suggested_action = ?, last_seen_at = datetime('now') "
                "WHERE error_id = ?",
                (message, sev, action, error_id),
            )
        if auto_commit and not conn.in_transaction:
            conn.commit()
        return error_id

    cursor = conn.execute(
        "INSERT INTO error_events("
        "fingerprint, module, error_code, severity, status, batch_id, target_path, "
        "drive_label, message, suggested_action"
        ") VALUES (?, ?, ?, ?, 'OPEN', ?, ?, ?, ?, ?)",
        (
            fp,
            module.strip(),
            error_code.strip().upper(),
            sev,
            batch_id,
            target_path,
            drive_label,
            message,
            action,
        ),
    )
    if auto_commit and not conn.in_transaction:
        conn.commit()
    return int(cursor.lastrowid or 0)


def resolve_error(conn: sqlite3.Connection, error_id: int, note: str = "") -> bool:
    """Mark an error event as RESOLVED with a timestamp and note. Returns True if updated."""
    cursor = conn.execute(
        "UPDATE error_events "
        "SET status = 'RESOLVED', resolved_at = datetime('now'), resolution_note = ? "
        "WHERE error_id = ?",
        (note.strip(), error_id),
    )
    if not conn.in_transaction:
        conn.commit()
    return cursor.rowcount > 0


def list_errors(
    conn: sqlite3.Connection,
    *,
    status: str | None = "OPEN",
    severity: str | None = None,
    batch_id: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    """Query error_events with optional filters and return rows as dictionaries."""
    clauses: list[str] = []
    params: list[Any] = []

    if status is not None:
        st = status.strip().upper()
        if st not in ERROR_STATUSES:
            raise ValueError(f"Invalid status filter {status!r}; expected one of {ERROR_STATUSES}")
        clauses.append("status = ?")
        params.append(st)

    if severity is not None:
        sev = severity.strip().upper()
        if sev not in ERROR_SEVERITIES:
            raise ValueError(f"Invalid severity filter {severity!r}")
        clauses.append("severity = ?")
        params.append(sev)

    if batch_id is not None:
        clauses.append("batch_id = ?")
        params.append(batch_id)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(max(1, min(limit, 1000)))
    query = (
        f"SELECT error_id, fingerprint, module, error_code, severity, status, batch_id, "
        f"target_path, drive_label, message, suggested_action, occurrence_count, "
        f"first_seen_at, last_seen_at, resolved_at, resolution_note "
        f"FROM error_events {where_sql} "
        f"ORDER BY last_seen_at DESC, error_id DESC LIMIT ?"
    )
    rows = conn.execute(query, params).fetchall()
    return [dict(row) for row in rows]


def summarize_errors(conn: sqlite3.Connection, batch_id: str | None = None) -> dict[str, int]:
    """Return counts of error events grouped by status and total."""
    if batch_id is not None:
        rows = conn.execute(
            "SELECT status, COUNT(*) AS cnt FROM error_events WHERE batch_id = ? GROUP BY status",
            (batch_id,),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT status, COUNT(*) AS cnt FROM error_events GROUP BY status"
        ).fetchall()

    summary: dict[str, int] = {st: 0 for st in ERROR_STATUSES}
    total = 0
    for row in rows:
        st = str(row["status"])
        cnt = int(row["cnt"])
        summary[st] = cnt
        total += cnt
    summary["TOTAL"] = total
    return summary


__all__ = ["list_errors", "record_error", "resolve_error", "summarize_errors"]
