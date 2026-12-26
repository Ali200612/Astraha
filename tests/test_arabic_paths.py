"""Tests for Arabic paths, Snap2HTML Base-36 parsing, and Tier-1 anomalies (Task 1.3)."""

from __future__ import annotations

import zipfile
from pathlib import Path

from app.db import init_db_by_kind
from app.parse_snapshots import (
    classify_content_role,
    decode_base36,
    flag_tier1_anomalies,
    import_snapshot_file,
    import_snapshot_zip,
    normalize_arabic_title,
    normalize_win_compare_path,
    parse_episode_nums,
    parse_episode_range,
    parse_season_num,
)

SAMPLE_HTML = """<!DOCTYPE html>
<html><head><script>
// [SNAPMETA]
meta = ["Server G", "2026-12-26T10:00:00", "Snap2HTML 2.52"];
// [SNAPDATA]
D.p(["G:\\\\مسلسلات انمي L\\\\مكتبة المسلسلات الانــمــــــي\\\\Naruto\\\\seson 1*0*1",
"1.mp4*4s0*1z0",
"30 والاخيرة.mp4*0*1z0",
"bad*star*name.mp4*2s0*1z0"]);
D.p(["G:\\\\$RECYCLE.BIN\\\\S-1-5-21*0*1", "deleted.mp4*0*1z0"]);
D.p(["G:\\\\found.000*0*1", "FILE0000.CHK*10*1z0"]);
D.p(["G:\\\\مكتبة التلفونات\\\\مقاطع*0*1", "short.mp4*100*1z0"]);
D.p(["G:\\\\Backup\\\\\u202bمسلسل تجريبي\u202c*0*1", "1.mp4*4s0*1z0"]);
</script></head></html>
"""


def test_decode_base36_and_win_compare() -> None:
    assert decode_base36("0") == 0
    assert decode_base36("4s0") == 4 * 36 * 36 + 28 * 36
    assert normalize_win_compare_path(r"\\?\F:\Show\Ep1.mp4 ") == normalize_win_compare_path(
        r"f:\show\ep1.mp4"
    )
    assert normalize_win_compare_path(r"\\?\UNC\Server\G\Show.") == r"\\server\g\show"


def test_arabic_normalization_season_and_episodes() -> None:
    raw = "\u202bمكتبة\u202c المسلسلات الانــمــــــي — الموسم الأوّل"
    assert normalize_arabic_title(raw) == "مكتبه المسلسلات الانمي — الموسم الاول"
    assert parse_season_num("seson 1") == 1
    assert parse_season_num("الموسم الأول") == 1
    assert parse_season_num("Season 03") == 3
    assert parse_episode_nums("Show.S02E08-E09.1080p.mkv") == [8, 9]
    assert parse_episode_nums("1.mp4") == [1]
    assert parse_episode_nums("30 والاخيرة.mp4") == [30]
    assert parse_episode_range("One Piece 1099.mp4") == (None, 1099, None, True)
    assert classify_content_role("Show.Sample.mp4") == "sample"
    assert classify_content_role("Movie.Trailer.mp4") == "trailer"
    assert classify_content_role("Anime.OVA.01.mkv") == "ova"


def test_import_snapshot_utf8_bom_rsplit_and_tier1_anomalies(tmp_path: Path) -> None:
    conn = init_db_by_kind(tmp_path / "istiraha.db", "istiraha")
    bom_bytes = b"\xef\xbb\xbf" + SAMPLE_HTML.encode("utf-8")
    snap_id = import_snapshot_file(conn, bom_bytes, "Server G.html")

    # System dirs ($RECYCLE.BIN and found.000) must be marked is_system_dir = 1.
    sys_count = conn.execute(
        "SELECT COUNT(*) FROM raw_snapshot WHERE snapshot_id = ? AND is_system_dir = 1",
        (snap_id,),
    ).fetchone()[0]
    assert sys_count == 2

    # rsplit('*', 2) must preserve filenames containing '*'.
    star_row = conn.execute(
        "SELECT file_name, size_bytes FROM raw_snapshot WHERE file_name = ?",
        ("bad*star*name.mp4",),
    ).fetchone()
    assert star_row is not None
    assert star_row["size_bytes"] == decode_base36("2s0")

    anomalies = flag_tier1_anomalies(conn, snap_id)
    assert anomalies["zero_byte"] == 1  # excludes $RECYCLE.BIN 0B file
    assert anomalies["exact_name_size_groups"] == 1  # 1.mp4 repeated in two folders
    assert anomalies["bidi_chars"] >= 1
    assert anomalies["tatweel"] >= 1
    assert anomalies["season_typo"] >= 1
    assert anomalies["bare_numeric_ep"] >= 2

    # Phone library tiny file must NOT be flagged SUSPECT_TINY.
    phone_flagged = conn.execute(
        "SELECT COUNT(*) FROM health_checks h JOIN raw_snapshot r ON r.id = h.raw_file_id "
        "WHERE r.file_name = 'short.mp4'"
    ).fetchone()[0]
    assert phone_flagged == 0
    conn.close()


def test_import_snapshot_zip_streams_members(tmp_path: Path) -> None:
    zip_path = tmp_path / "الجرد.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("Server G.html", SAMPLE_HTML)
        zf.writestr("Server H.html", SAMPLE_HTML.replace("Server G", "Server H"))

    conn = init_db_by_kind(tmp_path / "istiraha.db", "istiraha")
    snap_ids = import_snapshot_zip(conn, zip_path)
    assert len(snap_ids) == 2
    conn.close()
