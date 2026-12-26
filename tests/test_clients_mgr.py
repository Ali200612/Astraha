"""Unit tests for app/clients_mgr.py (Task 1.2)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.clients_mgr import backup_client_db, create_client, list_clients, restore_client_db
from app.db import open_db


def test_client_isolation_and_listing(tmp_path: Path) -> None:
    c1 = create_client(tmp_path, "al-noor", "استراحة النور")
    c2 = create_client(tmp_path, "al-fajr", "استراحة الفجر")
    assert c1 != c2
    for sub in ("snapshots", "reports", "backups", "logs"):
        assert (c1 / sub).is_dir()
        assert (c2 / sub).is_dir()

    conn1 = open_db(c1 / "istiraha.db")
    conn1.execute(
        "INSERT INTO series(content_type, canonical_title) VALUES ('series', 'Only In Noor')"
    )
    conn1.close()

    conn2 = open_db(c2 / "istiraha.db", readonly=True)
    assert conn2.execute("SELECT COUNT(*) FROM series").fetchone()[0] == 0
    conn2.close()

    listed = list_clients(tmp_path)
    assert [c["slug"] for c in listed] == ["al-fajr", "al-noor"]


def test_reject_path_traversal_slug(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Invalid client slug"):
        create_client(tmp_path, "../escape", "Bad")


def test_atomic_backup_and_restore(tmp_path: Path) -> None:
    cdir = create_client(tmp_path, "demo-shop", "متجر تجريبي")
    conn = open_db(cdir / "istiraha.db")
    conn.execute(
        "INSERT INTO series(content_type, canonical_title) VALUES ('series', 'Breaking Bad')"
    )
    conn.close()

    bkp = backup_client_db(cdir, "before_match")
    assert bkp.is_file()

    # Mutate live DB, then restore from backup.
    conn = open_db(cdir / "istiraha.db")
    conn.execute(
        "INSERT INTO series(content_type, canonical_title) VALUES ('series', 'Extra Show')"
    )
    assert conn.execute("SELECT COUNT(*) FROM series").fetchone()[0] == 2
    conn.close()

    restore_client_db(cdir, bkp)
    ro = open_db(cdir / "istiraha.db", readonly=True)
    titles = [r[0] for r in ro.execute("SELECT canonical_title FROM series").fetchall()]
    assert titles == ["Breaking Bad"]
    ro.close()
