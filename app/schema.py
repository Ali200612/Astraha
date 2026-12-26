"""SQLite DDL definitions matching SCHEMA.md v3.2.0 strictly (DDL only, no business logic)."""

from __future__ import annotations

import sqlite3

ISTIRAHA_DDL = """
CREATE TABLE IF NOT EXISTS schema_meta (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL,
    updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
) STRICT;

CREATE TABLE IF NOT EXISTS settings (
    scope       TEXT NOT NULL,
    key         TEXT NOT NULL,
    value_json  TEXT NOT NULL,
    updated_at  TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (scope, key)
) STRICT;

CREATE TABLE IF NOT EXISTS snapshots (
    snapshot_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    server_label    TEXT NOT NULL,
    source_file     TEXT NOT NULL,
    tool_version    TEXT,
    taken_at        TEXT NOT NULL,
    num_dirs        INTEGER NOT NULL DEFAULT 0,
    num_files       INTEGER NOT NULL DEFAULT 0,
    total_bytes     INTEGER NOT NULL DEFAULT 0,
    file_sha256     TEXT,
    imported_at     TEXT NOT NULL DEFAULT (datetime('now'))
) STRICT;

CREATE TABLE IF NOT EXISTS raw_snapshot (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    snapshot_id     INTEGER NOT NULL REFERENCES snapshots(snapshot_id),
    server_label    TEXT NOT NULL,
    full_path       TEXT NOT NULL,
    parent_path     TEXT NOT NULL,
    file_name       TEXT NOT NULL,
    ext             TEXT NOT NULL DEFAULT '',
    size_bytes      INTEGER NOT NULL,
    mtime_unix      INTEGER NOT NULL,
    category        TEXT NOT NULL CHECK (
        category IN ('video','audio','image','subtitle','doc','archive','exe','other')
    ),
    is_system_dir   INTEGER NOT NULL DEFAULT 0,
    root_section    TEXT,
    collapsed_path  TEXT
) STRICT;

CREATE INDEX IF NOT EXISTS idx_raw_snap_cat
    ON raw_snapshot(snapshot_id, category, is_system_dir);
CREATE INDEX IF NOT EXISTS idx_raw_snap_parent  ON raw_snapshot(parent_path);
CREATE INDEX IF NOT EXISTS idx_raw_snap_name_sz ON raw_snapshot(lower(file_name), size_bytes);

CREATE TRIGGER IF NOT EXISTS trg_raw_snapshot_no_update
BEFORE UPDATE ON raw_snapshot
BEGIN
    SELECT RAISE(ABORT, 'raw_snapshot is immutable: UPDATE forbidden');
END;

CREATE TRIGGER IF NOT EXISTS trg_raw_snapshot_no_delete
BEFORE DELETE ON raw_snapshot
BEGIN
    SELECT RAISE(ABORT, 'raw_snapshot is immutable: DELETE forbidden');
END;

CREATE TABLE IF NOT EXISTS series (
    series_id           INTEGER PRIMARY KEY AUTOINCREMENT,
    content_type        TEXT NOT NULL CHECK (content_type IN ('series','movie','movie_collection')),
    canonical_title     TEXT NOT NULL,
    original_title      TEXT,
    arabic_title        TEXT,
    media_section       TEXT,
    tmdb_id             INTEGER,
    tvmaze_id           INTEGER,
    anilist_id          INTEGER,
    collection_id       INTEGER,
    status              TEXT,
    first_air_year      INTEGER,
    expected_seasons    INTEGER,
    expected_episodes   INTEGER,
    next_episode_date   TEXT,
    vote_average        REAL,
    primary_provider    TEXT,
    match_confidence    REAL NOT NULL DEFAULT 0.0,
    is_locked_by_human  INTEGER NOT NULL DEFAULT 0,
    last_synced_at      TEXT
) STRICT;

CREATE UNIQUE INDEX IF NOT EXISTS uq_series_tmdb
    ON series(content_type, tmdb_id) WHERE tmdb_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_series_tvmaze
    ON series(content_type, tvmaze_id) WHERE tvmaze_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_series_anilist
    ON series(content_type, anilist_id) WHERE anilist_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS series_aliases (
    alias_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    series_id       INTEGER NOT NULL REFERENCES series(series_id),
    alias_text      TEXT NOT NULL,
    alias_norm      TEXT NOT NULL,
    lang            TEXT,
    source          TEXT NOT NULL
) STRICT;
CREATE INDEX IF NOT EXISTS idx_alias_norm ON series_aliases(alias_norm);

CREATE VIRTUAL TABLE IF NOT EXISTS series_fts USING fts5(
    series_id UNINDEXED,
    canonical_title,
    original_title,
    arabic_title,
    aliases_blob,
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TABLE IF NOT EXISTS episodes (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    series_id       INTEGER NOT NULL REFERENCES series(series_id),
    season_num      INTEGER NOT NULL,
    episode_num     INTEGER NOT NULL,
    raw_file_id     INTEGER REFERENCES raw_snapshot(id),
    title           TEXT,
    air_date        TEXT,
    expected_mins   INTEGER,
    is_present      INTEGER NOT NULL DEFAULT 0,
    episode_end     INTEGER,
    abs_episode_num INTEGER,
    is_double_ep    INTEGER NOT NULL DEFAULT 0,
    has_subtitle    INTEGER NOT NULL DEFAULT 0,
    quality_tag     TEXT,
    size_bytes      INTEGER,
    current_path    TEXT
) STRICT;

CREATE UNIQUE INDEX IF NOT EXISTS uq_ep_present
    ON episodes(series_id, season_num, episode_num, raw_file_id) WHERE raw_file_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_ep_missing
    ON episodes(series_id, season_num, episode_num) WHERE raw_file_id IS NULL;
CREATE INDEX IF NOT EXISTS idx_ep_key     ON episodes(series_id, season_num, episode_num);
CREATE INDEX IF NOT EXISTS idx_ep_missing ON episodes(is_present, air_date);

CREATE TABLE IF NOT EXISTS duplicates (
    dup_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    group_key       TEXT NOT NULL,
    dup_type        TEXT NOT NULL,
    raw_file_id     INTEGER REFERENCES raw_snapshot(id),
    series_id       INTEGER REFERENCES series(series_id),
    file_path       TEXT NOT NULL,
    size_bytes      INTEGER NOT NULL,
    keep_candidate  INTEGER NOT NULL DEFAULT 0,
    reason          TEXT,
    status          TEXT NOT NULL DEFAULT 'DETECTED'
) STRICT;

CREATE TABLE IF NOT EXISTS naming_issues (
    issue_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    raw_file_id     INTEGER REFERENCES raw_snapshot(id),
    server_label    TEXT NOT NULL,
    path            TEXT NOT NULL,
    issue_type      TEXT NOT NULL,
    severity        TEXT NOT NULL,
    suggested_fix   TEXT,
    detected_at     TEXT NOT NULL DEFAULT (datetime('now'))
) STRICT;

CREATE TABLE IF NOT EXISTS disk_health_logs (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    server_label        TEXT NOT NULL,
    disk_model          TEXT,
    disk_serial         TEXT NOT NULL,
    smart_status        TEXT NOT NULL CHECK (smart_status IN ('GREEN','YELLOW','RED','UNKNOWN')),
    power_on_hours      INTEGER,
    temperature_c       INTEGER,
    reallocated_sectors INTEGER,
    pending_sectors     INTEGER,
    free_bytes          INTEGER,
    total_bytes         INTEGER,
    raw_json            TEXT,
    checked_at          TEXT NOT NULL DEFAULT (datetime('now'))
) STRICT;

CREATE TABLE IF NOT EXISTS health_checks (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    raw_file_id     INTEGER NOT NULL REFERENCES raw_snapshot(id),
    check_tier      INTEGER NOT NULL,
    status          TEXT NOT NULL CHECK (
        status IN (
            'OK','CORRUPT_ZERO_BYTE','CORRUPT_UNREADABLE',
            'SUSPECT_TRUNCATED','SUSPECT_TINY','CORRUPT_DECODE','LOCKED'
        )
    ),
    duration_sec    REAL,
    expected_sec    REAL,
    width           INTEGER,
    height          INTEGER,
    codec_video     TEXT,
    codec_audio     TEXT,
    bitrate_bps     INTEGER,
    eof_check_ok    INTEGER,
    error_detail    TEXT,
    file_size_at    INTEGER NOT NULL,
    file_mtime_at   INTEGER NOT NULL,
    checked_at      TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (raw_file_id, check_tier)
) STRICT;

CREATE TABLE IF NOT EXISTS tasks (
    task_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    job_type        TEXT NOT NULL,
    payload_ref     TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'PENDING' CHECK (
        status IN ('PENDING','IN_PROGRESS','DONE','FAILED','SKIPPED')
    ),
    attempts        INTEGER NOT NULL DEFAULT 0,
    last_error      TEXT,
    updated_at      TEXT NOT NULL DEFAULT (datetime('now'))
) STRICT;
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(job_type, status, task_id);

CREATE TABLE IF NOT EXISTS migration_plan (
    plan_id            INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id           TEXT,
    raw_file_id        INTEGER REFERENCES raw_snapshot(id),
    companion_group_id TEXT,
    is_companion       INTEGER NOT NULL DEFAULT 0,
    scope_tag          TEXT,
    action             TEXT NOT NULL CHECK (
        action IN ('RENAME_IN_PLACE','COPY_VERIFY_MOVE','QUARANTINE_DUP','SKIP_CONFLICT')
    ),
    old_path           TEXT NOT NULL,
    target_drive       TEXT,
    proposed_path      TEXT NOT NULL,
    size_bytes         INTEGER NOT NULL,
    reason             TEXT NOT NULL,
    approved           TEXT NOT NULL DEFAULT 'NO' CHECK (approved IN ('NO','YES','HOLD')),
    exec_status        TEXT NOT NULL DEFAULT 'PENDING' CHECK (
        exec_status IN (
            'PENDING','COPYING','VERIFIED_TMP','DONE',
            'DEFERRED_LOCKED','FAILED','SKIP_CONFLICT','ROLLED_BACK'
        )
    ),
    source_hash        TEXT,
    dest_hash          TEXT,
    error_message      TEXT,
    quarantine_exp     TEXT,
    updated_at         TEXT NOT NULL DEFAULT (datetime('now'))
) STRICT;
CREATE INDEX IF NOT EXISTS idx_plan_exec ON migration_plan(approved, exec_status, plan_id);

CREATE TABLE IF NOT EXISTS path_history (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    raw_file_id     INTEGER REFERENCES raw_snapshot(id),
    old_path        TEXT NOT NULL,
    new_path        TEXT NOT NULL,
    moved_at        TEXT NOT NULL DEFAULT (datetime('now')),
    batch_id        TEXT
) STRICT;

CREATE TABLE IF NOT EXISTS rollback_log (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id        TEXT NOT NULL,
    plan_id         INTEGER REFERENCES migration_plan(plan_id),
    action          TEXT NOT NULL,
    from_path       TEXT NOT NULL,
    to_path         TEXT NOT NULL,
    size_bytes      INTEGER NOT NULL,
    hash_before     TEXT,
    hash_after      TEXT,
    executed_at     TEXT NOT NULL DEFAULT (datetime('now')),
    rolled_back_at  TEXT
) STRICT;

CREATE TABLE IF NOT EXISTS cross_links (
    link_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    branch_name     TEXT NOT NULL,
    link_file_path  TEXT NOT NULL,
    target_unc_path TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'PLANNED',
    updated_at      TEXT NOT NULL DEFAULT (datetime('now'))
) STRICT;

CREATE TABLE IF NOT EXISTS error_events (
    error_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    fingerprint      TEXT NOT NULL UNIQUE,
    module           TEXT NOT NULL,
    error_code       TEXT NOT NULL,
    severity         TEXT NOT NULL CHECK (severity IN ('INFO', 'WARNING', 'ERROR', 'CRITICAL')),
    status           TEXT NOT NULL DEFAULT 'OPEN' CHECK (
        status IN ('OPEN', 'RETRYING', 'RESOLVED', 'IGNORED')
    ),
    batch_id         TEXT,
    target_path      TEXT,
    drive_label      TEXT,
    message          TEXT NOT NULL,
    suggested_action TEXT NOT NULL,
    occurrence_count INTEGER NOT NULL DEFAULT 1,
    first_seen_at    TEXT NOT NULL DEFAULT (datetime('now')),
    last_seen_at     TEXT NOT NULL DEFAULT (datetime('now')),
    resolved_at      TEXT,
    resolution_note  TEXT
) STRICT;
CREATE INDEX IF NOT EXISTS idx_err_status_sev ON error_events(status, severity, last_seen_at);
CREATE INDEX IF NOT EXISTS idx_err_batch      ON error_events(batch_id, status);
"""

UNRESOLVED_DDL = """
CREATE TABLE IF NOT EXISTS unresolved_items (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    raw_parent_path TEXT NOT NULL,
    folder_name     TEXT NOT NULL,
    media_section   TEXT,
    video_count     INTEGER NOT NULL DEFAULT 0,
    total_bytes     INTEGER NOT NULL DEFAULT 0,
    top_candidates  TEXT,
    reason          TEXT NOT NULL,
    manual_tmdb_id  INTEGER,
    resolved        INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
) STRICT;
"""

GLOBAL_CACHE_DDL = """
CREATE TABLE IF NOT EXISTS provider_cache (
    provider_id     TEXT NOT NULL,
    endpoint_key    TEXT NOT NULL,
    response_json   TEXT NOT NULL,
    http_status     INTEGER NOT NULL,
    fetched_at      TEXT NOT NULL DEFAULT (datetime('now')),
    expires_at      TEXT NOT NULL,
    PRIMARY KEY (provider_id, endpoint_key)
) STRICT;
CREATE INDEX IF NOT EXISTS idx_cache_exp ON provider_cache(expires_at);
"""


def init_istiraha_db(conn: sqlite3.Connection, schema_version: str = "3.2") -> None:
    """Create all tables, indexes, triggers, and FTS5 table inside istiraha.db."""
    conn.executescript(ISTIRAHA_DDL)
    conn.execute(
        "INSERT INTO schema_meta(key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=datetime('now')",
        ("schema_version", schema_version),
    )
    conn.commit()


def init_unresolved_db(conn: sqlite3.Connection) -> None:
    """Create unresolved_items table inside unresolved.db."""
    conn.executescript(UNRESOLVED_DDL)
    conn.commit()


def init_global_cache_db(conn: sqlite3.Connection) -> None:
    """Create provider_cache table inside global_cache.db."""
    conn.executescript(GLOBAL_CACHE_DDL)
    conn.commit()


__all__ = [
    "GLOBAL_CACHE_DDL",
    "ISTIRAHA_DDL",
    "UNRESOLVED_DDL",
    "init_global_cache_db",
    "init_istiraha_db",
    "init_unresolved_db",
]
