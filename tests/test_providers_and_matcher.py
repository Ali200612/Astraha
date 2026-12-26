"""Tests for provider configs, matcher fallback, 429 retry, remake guard, and Arabic FTS5."""

from __future__ import annotations

import json
from pathlib import Path

from app.db import init_db_by_kind
from app.matcher import (
    compute_match_confidence,
    get_nested,
    load_provider_config,
    match_series_batch,
    rebuild_series_fts,
    search_series_fts,
)

PROVIDERS_DIR = Path(__file__).resolve().parent.parent / "providers"


def test_load_all_provider_configs() -> None:
    for fname in ("tmdb.json", "tvmaze.json", "anilist.json"):
        cfg = load_provider_config(PROVIDERS_DIR / fname)
        assert cfg["id"] in {"tmdb", "tvmaze", "anilist"}
        assert "base_url" in cfg


def test_get_nested_and_remake_year_guard() -> None:
    assert get_nested({"a": None}, "a.b.c", default="fallback") == "fallback"
    assert get_nested({"a": {"b": 42}}, "a.b") == 42

    # Same title, 12-year gap (remake): must stay well below 0.85 threshold.
    remake_score = compute_match_confidence("Hunter x Hunter", 2011, ["Hunter x Hunter"], 1999)
    assert remake_score < 0.60

    exact_score = compute_match_confidence("Hunter x Hunter", 2011, ["Hunter x Hunter"], 2011)
    assert exact_score == 1.0


def test_retry_429_fallback_and_unresolved_isolation(tmp_path: Path) -> None:
    ist_conn = init_db_by_kind(tmp_path / "istiraha.db", "istiraha")
    unres_conn = init_db_by_kind(tmp_path / "unresolved.db", "unresolved")
    cache_conn = init_db_by_kind(tmp_path / "global_cache.db", "cache")

    ist_conn.execute(
        "INSERT INTO series(content_type, canonical_title, media_section, first_air_year) "
        "VALUES ('series', 'Breaking Bad', 'foreign', 2008)"
    )
    ist_conn.execute(
        "INSERT INTO series(content_type, canonical_title, media_section, first_air_year) "
        "VALUES ('series', 'Completely Unknown Show XYZ', 'foreign', 2022)"
    )
    ist_conn.execute(
        "INSERT INTO series(content_type, canonical_title, media_section, is_locked_by_human) "
        "VALUES ('series', 'Locked Manual Show', 'foreign', 1)"
    )
    ist_conn.commit()

    calls: list[str] = []
    tmdb_attempts = {"count": 0}

    def fake_fetch(
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes | None,
        timeout_sec: float,
    ) -> tuple[int, str]:
        calls.append(url)
        if "themoviedb.org" in url and "Breaking" in url:
            tmdb_attempts["count"] += 1
            if tmdb_attempts["count"] == 1:
                return 429, "{}"
            return 200, json.dumps(
                {
                    "results": [
                        {
                            "id": 1396,
                            "name": "Breaking Bad",
                            "original_name": "Breaking Bad",
                            "first_air_date": "2008-01-20",
                            "vote_average": 8.9,
                        }
                    ]
                }
            )
        if "themoviedb.org" in url:
            return 500, "{}"
        if "tvmaze.com" in url:
            return 200, "[]"
        return 404, "{}"

    stats = match_series_batch(
        ist_conn,
        unres_conn,
        cache_conn,
        "foreign",
        providers_dir=PROVIDERS_DIR,
        http_fetch=fake_fetch,
        sleep_fn=lambda _: None,
    )
    assert stats["matched"] == 1
    assert stats["unresolved"] == 1
    assert stats["skipped_locked"] == 1
    assert tmdb_attempts["count"] == 2  # retried after 429

    # Low-confidence/unmatched item is isolated in unresolved.db.
    unres_rows = unres_conn.execute("SELECT folder_name, reason FROM unresolved_items").fetchall()
    assert len(unres_rows) == 1
    assert unres_rows[0]["folder_name"] == "Completely Unknown Show XYZ"

    # Global cache must never contain local client paths.
    cache_keys = [
        r[0] for r in cache_conn.execute("SELECT endpoint_key FROM provider_cache").fetchall()
    ]
    assert all("istiraha" not in k and "tmp" not in k for k in cache_keys)

    ist_conn.close()
    unres_conn.close()
    cache_conn.close()


def test_arabic_fts5_search_normalizes_hamza_and_diacritics(tmp_path: Path) -> None:
    conn = init_db_by_kind(tmp_path / "istiraha.db", "istiraha")
    conn.execute(
        "INSERT INTO series(content_type, canonical_title, arabic_title, media_section) "
        "VALUES ('series', 'The Family', 'الأُسْرَة', 'arabic')"
    )
    conn.commit()
    assert rebuild_series_fts(conn) == 1
    hits = search_series_fts(conn, "الاسره")
    assert len(hits) == 1
    assert hits[0]["canonical_title"] == "The Family"
    conn.close()
