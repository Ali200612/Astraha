"""Isolated per-client directory management and atomic SQLite backups (AGENTS.md Rule 5)."""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.constants import SCHEMA_VERSION, SUITE_VERSION
from app.db import init_db_by_kind, open_db

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_\-]{1,48}$")
_TAG_RE = re.compile(r"[^a-zA-Z0-9_\-]+")
_CLIENT_SUBDIRS = ("snapshots", "reports", "backups", "logs")


def _validate_slug(slug: str) -> str:
    """Validate client slug to enforce strict tenant isolation and block path traversal."""
    normalized = slug.strip().lower()
    if not _SLUG_RE.match(normalized):
        raise ValueError(
            f"Invalid client slug {slug!r}: use 2-49 chars of lowercase a-z, 0-9, '-', '_'"
        )
    return normalized


def create_client(base_dir: Path, slug: str, display_name: str) -> Path:
    """Create an isolated client workspace with subdirs, metadata, and initialized databases."""
    safe_slug = _validate_slug(slug)
    clean_name = display_name.strip()
    if not clean_name:
        raise ValueError("display_name must not be empty")

    client_dir = (base_dir / safe_slug).resolve()
    resolved_base = base_dir.resolve()
    if resolved_base not in client_dir.parents:
        raise ValueError(f"Client path escapes base directory: {client_dir}")

    client_dir.mkdir(parents=True, exist_ok=True)
    for sub in _CLIENT_SUBDIRS:
        (client_dir / sub).mkdir(parents=True, exist_ok=True)

    meta_path = client_dir / "client.json"
    if not meta_path.is_file():
        metadata: dict[str, Any] = {
            "slug": safe_slug,
            "display_name": clean_name,
            "suite_version": SUITE_VERSION,
            "schema_version": SCHEMA_VERSION,
            "created_at": datetime.now(UTC).isoformat(),
        }
        tmp_path = meta_path.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp_path.replace(meta_path)

    istiraha_conn = init_db_by_kind(client_dir / "istiraha.db", "istiraha")
    istiraha_conn.close()
    unresolved_conn = init_db_by_kind(client_dir / "unresolved.db", "unresolved")
    unresolved_conn.close()

    return client_dir


def list_clients(base_dir: Path) -> list[dict[str, Any]]:
    """Return metadata for all isolated client workspaces inside base_dir."""
    if not base_dir.is_dir():
        return []
    clients: list[dict[str, Any]] = []
    for entry in sorted(base_dir.iterdir()):
        if not entry.is_dir():
            continue
        meta_path = entry / "client.json"
        if not meta_path.is_file():
            continue
        meta = json.loads(meta_path.read_text(encoding="utf-8-sig"))
        if isinstance(meta, dict):
            meta["path"] = str(entry)
            clients.append(meta)
    return clients


def backup_client_db(client_dir: Path, tag: str) -> Path:
    """Create an atomic consistent backup of istiraha.db via sqlite3.Connection.backup()."""
    src_db = client_dir / "istiraha.db"
    if not src_db.is_file():
        raise FileNotFoundError(f"Client database not found: {src_db}")

    backups_dir = client_dir / "backups"
    backups_dir.mkdir(parents=True, exist_ok=True)
    safe_tag = _TAG_RE.sub("_", tag.strip()).strip("_") or "manual"
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    dest_path = backups_dir / f"istiraha_{safe_tag}_{stamp}.db"
    tmp_path = dest_path.with_suffix(".db.tmp")

    src_conn = open_db(src_db, readonly=True)
    dst_conn = sqlite3.connect(str(tmp_path), timeout=10.0)
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()

    tmp_path.replace(dest_path)
    return dest_path


def restore_client_db(client_dir: Path, backup_path: Path) -> Path:
    """Restore istiraha.db from a backup file using sqlite3.Connection.backup()."""
    if not backup_path.is_file():
        raise FileNotFoundError(f"Backup file not found: {backup_path}")
    target_db = client_dir / "istiraha.db"
    src_conn = open_db(backup_path, readonly=True)
    dst_conn = open_db(target_db, readonly=False)
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()
    return target_db


__all__ = ["backup_client_db", "create_client", "list_clients", "restore_client_db"]
