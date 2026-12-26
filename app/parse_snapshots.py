"""Snap2HTML parser, Base-36 decoder, Arabic normalizer, and Tier-1 anomaly detector."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import zipfile
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.constants import (
    ARCHIVE_EXTS,
    AUDIO_EXTS,
    BIDI_CONTROL_CHARS,
    DEFAULT_WAL_CHECKPOINT_INTERVAL,
    DOC_EXTS,
    EXE_EXTS,
    IMAGE_EXTS,
    SUBTITLE_EXTS,
    SYSTEM_DIR_EXACT,
    SYSTEM_DIR_REGEX,
    TINY_VIDEO_THRESHOLD_BYTES,
    VIDEO_EXTS,
)
from app.db import wal_checkpoint

_SYSTEM_DIR_RE = re.compile(SYSTEM_DIR_REGEX, re.IGNORECASE)
_BIDI_TRANS = str.maketrans("", "", BIDI_CONTROL_CHARS)
_AR_DIACRITICS_RE = re.compile(r"[\u064b-\u065f\u0670]")
_TATWEEL_RE = re.compile(r"\u0640+")
_WHITESPACE_RE = re.compile(r"\s+")
_META_LINE_RE = re.compile(r'^\s*meta\s*=\s*(\[.*\])\s*;?\s*$')
_DATA_LINE_RE = re.compile(r'^\s*D\.p\((.+)\)\s*;?\s*$')

_AR_ORDINALS: dict[str, int] = {
    "الاول": 1,
    "اول": 1,
    "الأول": 1,
    "الثاني": 2,
    "ثاني": 2,
    "الثالث": 3,
    "ثالث": 3,
    "الرابع": 4,
    "رابع": 4,
    "الخامس": 5,
    "خامس": 5,
    "السادس": 6,
    "سادس": 6,
    "السابع": 7,
    "سابع": 7,
    "الثامن": 8,
    "ثامن": 8,
    "التاسع": 9,
    "تاسع": 9,
    "العاشر": 10,
    "عاشر": 10,
}

_SEASON_RE = re.compile(
    r"(?i)(?:^|[\s._\-\[\(])(?:s|season|seson|seazon|seas)\s*0*(\d{1,2})(?=$|[\s._\-\]\)/\\])"
)
_AR_SEASON_NUM_RE = re.compile(r"(?:الموسم|موسم|الجزء|جزء)\s*0*(\d{1,2})")
_SXXEXX_RANGE_RE = re.compile(
    r"(?i)S(\d{1,2})[\s._\-]*E(\d{1,4})(?:[\s._\-]*E?(\d{1,4}))?"
)
_ALT_X_RE = re.compile(r"(?i)(?:^|[\s._\-\[\(])(\d{1,2})x(\d{1,4})(?=$|[\s._\-\]\)/\\])")
_EP_PREFIX_RE = re.compile(
    r"(?i)(?:^|[\s._\-\[\(])(?:ep|episode|e|الحلقه|حلقه|ح)\s*0*(\d{1,4})"
    r"(?:\s*(?:-|–|&|و)\s*0*(\d{1,4}))?(?=$|[\s._\-\]\)/\\]|والاخير)"
)
_BARE_NUMERIC_RE = re.compile(r"^\s*(\d{1,4})(?:\s*(?:-|–)\s*(\d{1,4}))?(?:\s*والاخير[ةه]?)?\s*$")
_TRAILING_ABS_RE = re.compile(r"[\s._\-]+0*(\d{2,4})(?:\s*(?:1080p|720p|480p|web|hd|sub))?", re.I)

_SAMPLE_RE = re.compile(r"(?i)\b(?:sample|preview)\b")
_TRAILER_RE = re.compile(r"(?i)\b(?:trailer|teaser|promo|اعلان|تريلر)\b")
_OVA_RE = re.compile(r"(?i)\b(?:ova|ona|oad)\b")
_SPECIAL_RE = re.compile(r"(?i)\b(?:special|sp\d+|خاص|خاصة|اوفا)\b")
_EXTRA_RE = re.compile(r"(?i)\b(?:extra|bonus|behind the scenes|making of|كواليس)\b")


def decode_base36(value: str) -> int:
    """Decode a non-negative Base-36 string (as used by Snap2HTML) to an integer."""
    cleaned = value.strip()
    if not cleaned:
        return 0
    return int(cleaned, 36)


def normalize_win_compare_path(path: str) -> str:
    """Normalize a Windows path for case-insensitive NTFS collision comparisons."""
    p = path.strip()
    if p.startswith("\\\\?\\UNC\\"):
        p = "\\\\" + p[8:]
    elif p.startswith("\\\\?\\"):
        p = p[4:]
    p = p.replace("/", "\\")
    prefix = "\\\\" if p.startswith("\\\\") else ""
    parts = [seg.rstrip(". ") for seg in p.lstrip("\\").split("\\") if seg]
    normalized = prefix + "\\".join(parts)
    return normalized.casefold()


def normalize_arabic_title(text: str) -> str:
    """Remove bidi marks, diacritics, and tatweel; unify Arabic letter variants for matching."""
    cleaned = text.translate(_BIDI_TRANS)
    cleaned = _AR_DIACRITICS_RE.sub("", cleaned)
    cleaned = _TATWEEL_RE.sub("", cleaned)
    cleaned = (
        cleaned.replace("أ", "ا")
        .replace("إ", "ا")
        .replace("آ", "ا")
        .replace("ة", "ه")
        .replace("ى", "ي")
        .replace("ؤ", "و")
        .replace("ئ", "ي")
    )
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()
    return cleaned


def _categorize_ext(ext: str) -> str:
    low = ext.lower()
    if low in VIDEO_EXTS:
        return "video"
    if low in SUBTITLE_EXTS:
        return "subtitle"
    if low in AUDIO_EXTS:
        return "audio"
    if low in IMAGE_EXTS:
        return "image"
    if low in DOC_EXTS:
        return "doc"
    if low in ARCHIVE_EXTS:
        return "archive"
    if low in EXE_EXTS:
        return "exe"
    return "other"


def _is_system_segment(segment: str) -> bool:
    norm = segment.strip().lower()
    return norm in SYSTEM_DIR_EXACT or bool(_SYSTEM_DIR_RE.match(norm))


def _collapse_nested_folders(path: str) -> str:
    """Collapse consecutive duplicate or near-duplicate normalized folder names for display."""
    raw_parts = [p for p in path.replace("/", "\\").split("\\") if p]
    if len(raw_parts) <= 2:
        return path
    collapsed: list[str] = [raw_parts[0]]
    prev_norm = normalize_arabic_title(raw_parts[0]).casefold()
    for part in raw_parts[1:]:
        cur_norm = normalize_arabic_title(part).casefold()
        if cur_norm and cur_norm == prev_norm:
            continue
        collapsed.append(part)
        prev_norm = cur_norm
    return "\\".join(collapsed)


def classify_content_role(file_name: str) -> str:
    """Classify a video filename as episode, special, ova, sample, trailer, or extra."""
    stem = Path(file_name).stem
    if _SAMPLE_RE.search(stem):
        return "sample"
    if _TRAILER_RE.search(stem):
        return "trailer"
    if _OVA_RE.search(stem):
        return "ova"
    if _SPECIAL_RE.search(stem):
        return "special"
    if _EXTRA_RE.search(stem):
        return "extra"
    return "episode"


def parse_season_num(folder_name: str) -> int | None:
    """Extract season number from English/typo/Arabic season folder names."""
    norm = normalize_arabic_title(folder_name)
    match = _SEASON_RE.search(norm)
    if match:
        return int(match.group(1))
    ar_num = _AR_SEASON_NUM_RE.search(norm)
    if ar_num:
        return int(ar_num.group(1))
    for word, num in _AR_ORDINALS.items():
        if word in norm and ("الموسم" in norm or "الجزء" in norm or "موسم" in norm):
            return num
    return None


def parse_episode_range(file_name: str) -> tuple[int | None, int | None, int | None, bool]:
    """Parse (season, ep_start, ep_end, is_absolute) from a video filename."""
    stem = normalize_arabic_title(Path(file_name).stem)

    m = _SXXEXX_RANGE_RE.search(stem)
    if m:
        season = int(m.group(1))
        ep_start = int(m.group(2))
        ep_end = int(m.group(3)) if m.group(3) else None
        return (season, ep_start, ep_end, False)

    m = _ALT_X_RE.search(stem)
    if m:
        return (int(m.group(1)), int(m.group(2)), None, False)

    m = _EP_PREFIX_RE.search(stem)
    if m:
        ep_start = int(m.group(1))
        ep_end = int(m.group(2)) if m.group(2) else None
        return (None, ep_start, ep_end, False)

    m = _BARE_NUMERIC_RE.match(stem)
    if m:
        ep_start = int(m.group(1))
        ep_end = int(m.group(2)) if m.group(2) else None
        return (None, ep_start, ep_end, False)

    m = _TRAILING_ABS_RE.search(stem)
    if m:
        ep = int(m.group(1))
        if 1 <= ep <= 2500:
            return (None, ep, None, True)

    return (None, None, None, False)


def parse_episode_nums(file_name: str) -> list[int]:
    """Return expanded list of episode numbers parsed from a filename."""
    _, ep_start, ep_end, _ = parse_episode_range(file_name)
    if ep_start is None:
        return []
    if ep_end is not None and ep_end >= ep_start and (ep_end - ep_start) <= 10:
        return list(range(ep_start, ep_end + 1))
    return [ep_start]


def _extract_snap_sections(text: str) -> tuple[dict[str, Any], list[list[str]]]:
    """Extract metadata dict and raw D.p([...]) entries (single- or multi-line)."""
    meta: dict[str, Any] = {}
    dirs: list[list[str]] = []

    in_meta = False
    in_data = False
    buffer: list[str] = []
    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if "// [SNAPMETA]" in stripped:
            in_meta = True
            in_data = False
            continue
        if "// [SNAPDATA]" in stripped:
            in_meta = False
            in_data = True
            continue
        if stripped.startswith("// ["):
            in_meta = False
            in_data = False
            buffer.clear()
            continue

        if in_meta:
            m_meta = _META_LINE_RE.match(stripped)
            if m_meta:
                parsed = json.loads(m_meta.group(1))
                if isinstance(parsed, list) and parsed:
                    meta["raw_meta"] = parsed
                    if isinstance(parsed[0], str):
                        meta["server_label"] = parsed[0]
                    if len(parsed) >= 2 and isinstance(parsed[1], str):
                        meta["taken_at"] = parsed[1]
                    if len(parsed) >= 3 and isinstance(parsed[2], str):
                        meta["tool_version"] = parsed[2]
        elif in_data:
            if not buffer:
                if not stripped.startswith("D.p("):
                    continue
                buffer.append(stripped)
            else:
                buffer.append(stripped)
            joined = " ".join(buffer)
            if joined.endswith(");") or joined.endswith(")"):
                m_data = _DATA_LINE_RE.match(joined)
                if m_data:
                    arr = json.loads("[" + m_data.group(1) + "]")
                    if len(arr) == 1 and isinstance(arr[0], list):
                        arr = arr[0]
                    if isinstance(arr, list) and arr:
                        dirs.append([str(item) for item in arr])
                buffer.clear()
    return meta, dirs


def _split_file_entry(entry: str) -> tuple[str, int, int]:
    """Safely parse 'filename*size36*mtime36' using rsplit('*', 2)."""
    parts = entry.rsplit("*", 2)
    if len(parts) == 3:
        name, size_s, mtime_s = parts
        try:
            return name, decode_base36(size_s), decode_base36(mtime_s)
        except ValueError:
            return name, 0, 0
    return entry, 0, 0


def import_snapshot_file(
    conn: sqlite3.Connection,
    html_or_bytes: str | bytes,
    source_file: str,
) -> int:
    """Parse one Snap2HTML HTML document and insert rows into snapshots and raw_snapshot."""
    if isinstance(html_or_bytes, bytes):
        sha256 = hashlib.sha256(html_or_bytes).hexdigest()
        text = html_or_bytes.decode("utf-8-sig", errors="replace")
    else:
        raw_bytes = html_or_bytes.encode("utf-8", errors="replace")
        sha256 = hashlib.sha256(raw_bytes).hexdigest()
        text = html_or_bytes.lstrip("\ufeff")

    meta, raw_dirs = _extract_snap_sections(text)
    taken_at = str(meta.get("taken_at") or datetime.now(UTC).isoformat())
    tool_version = str(meta.get("tool_version") or "Snap2HTML")
    server_label = str(meta.get("server_label") or Path(source_file).stem)

    if raw_dirs and raw_dirs[0]:
        first_header = raw_dirs[0][0].split("*")[0].strip()
        if first_header:
            server_label = first_header

    cursor = conn.execute(
        "INSERT INTO snapshots(server_label, source_file, tool_version, taken_at, file_sha256) "
        "VALUES (?, ?, ?, ?, ?)",
        (server_label, source_file, tool_version, taken_at, sha256),
    )
    snapshot_id = int(cursor.lastrowid or 0)

    num_dirs = 0
    num_files = 0
    total_bytes = 0
    writes_since_ckpt = 0
    visited_dirs: set[str] = set()
    batch_rows: list[tuple[Any, ...]] = []

    for dir_arr in raw_dirs:
        if not dir_arr:
            continue
        dir_header = dir_arr[0]
        dir_path, _, _ = _split_file_entry(dir_header)
        dir_path = dir_path.strip()
        if not dir_path:
            continue
        norm_dir_key = normalize_win_compare_path(dir_path)
        if norm_dir_key in visited_dirs:
            continue
        visited_dirs.add(norm_dir_key)
        num_dirs += 1

        segments = [s for s in dir_path.replace("/", "\\").split("\\") if s]
        is_sys = 1 if any(_is_system_segment(seg) for seg in segments) else 0
        root_section = segments[1] if len(segments) >= 2 else (segments[0] if segments else "")
        collapsed_dir = _collapse_nested_folders(dir_path)

        # Snap2HTML trailing elements can be child dir index metadata (non-file strings).
        for entry in dir_arr[1:]:
            if "*" not in entry:
                continue
            file_name, size_bytes, mtime_unix = _split_file_entry(entry)
            if not file_name:
                continue
            ext = Path(file_name).suffix.lower()
            category = _categorize_ext(ext)
            sep = "" if dir_path.endswith("\\") else "\\"
            full_path = f"{dir_path}{sep}{file_name}"
            batch_rows.append(
                (
                    snapshot_id,
                    server_label,
                    full_path,
                    dir_path,
                    file_name,
                    ext,
                    size_bytes,
                    mtime_unix,
                    category,
                    is_sys,
                    root_section,
                    collapsed_dir,
                )
            )
            num_files += 1
            total_bytes += size_bytes

            if len(batch_rows) >= DEFAULT_WAL_CHECKPOINT_INTERVAL:
                conn.executemany(
                    "INSERT INTO raw_snapshot("
                    "snapshot_id, server_label, full_path, parent_path, file_name, ext, "
                    "size_bytes, mtime_unix, category, is_system_dir, root_section, collapsed_path"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    batch_rows,
                )
                conn.commit()
                writes_since_ckpt += len(batch_rows)
                batch_rows.clear()
                if writes_since_ckpt >= DEFAULT_WAL_CHECKPOINT_INTERVAL:
                    wal_checkpoint(conn)
                    writes_since_ckpt = 0

    if batch_rows:
        conn.executemany(
            "INSERT INTO raw_snapshot("
            "snapshot_id, server_label, full_path, parent_path, file_name, ext, "
            "size_bytes, mtime_unix, category, is_system_dir, root_section, collapsed_path"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            batch_rows,
        )
        batch_rows.clear()

    conn.execute(
        "UPDATE snapshots SET num_dirs = ?, num_files = ?, total_bytes = ? WHERE snapshot_id = ?",
        (num_dirs, num_files, total_bytes, snapshot_id),
    )
    conn.commit()
    wal_checkpoint(conn)
    return snapshot_id


def import_snapshot_zip(conn: sqlite3.Connection, zip_path: Path) -> list[int]:
    """Stream Snap2HTML HTML files one at a time from a .zip archive to bound memory usage."""
    if not zip_path.is_file():
        raise FileNotFoundError(f"Snapshot archive not found: {zip_path}")
    snapshot_ids: list[int] = []
    with zipfile.ZipFile(zip_path, mode="r") as zf:
        html_members = sorted(
            name for name in zf.namelist() if name.lower().endswith((".html", ".htm"))
        )
        for member in html_members:
            with zf.open(member, mode="r") as fh:
                raw_bytes = fh.read()
            snap_id = import_snapshot_file(conn, raw_bytes, source_file=member)
            snapshot_ids.append(snap_id)
    return snapshot_ids


def flag_tier1_anomalies(conn: sqlite3.Connection, snapshot_id: int) -> dict[str, int]:
    """Detect zero-byte, tiny, duplicate name+size, and naming issues for a snapshot."""
    counts: dict[str, int] = defaultdict(int)
    dup_groups: dict[tuple[str, int], list[sqlite3.Row]] = defaultdict(list)

    cursor = conn.execute(
        "SELECT id, server_label, full_path, parent_path, file_name, size_bytes, "
        "mtime_unix, category, is_system_dir, collapsed_path "
        "FROM raw_snapshot WHERE snapshot_id = ? AND is_system_dir = 0",
        (snapshot_id,),
    )

    while True:
        rows = cursor.fetchmany(500)
        if not rows:
            break
        for row in rows:
            raw_id = int(row["id"])
            server_label = str(row["server_label"])
            full_path = str(row["full_path"])
            parent_path = str(row["parent_path"])
            file_name = str(row["file_name"])
            size_bytes = int(row["size_bytes"])
            mtime_unix = int(row["mtime_unix"])
            category = str(row["category"])
            collapsed = str(row["collapsed_path"] or parent_path)

            if any(ch in full_path for ch in BIDI_CONTROL_CHARS):
                conn.execute(
                    "INSERT INTO naming_issues(raw_file_id, server_label, path, issue_type, "
                    "severity, suggested_fix) VALUES (?, ?, ?, 'bidi_chars', 'warn', ?)",
                    (raw_id, server_label, full_path, full_path.translate(_BIDI_TRANS)),
                )
                counts["bidi_chars"] += 1

            if "\u0640" in full_path:
                conn.execute(
                    "INSERT INTO naming_issues(raw_file_id, server_label, path, issue_type, "
                    "severity, suggested_fix) VALUES (?, ?, ?, 'tatweel', 'info', ?)",
                    (raw_id, server_label, full_path, _TATWEEL_RE.sub("", full_path)),
                )
                counts["tatweel"] += 1

            if collapsed != parent_path:
                conn.execute(
                    "INSERT INTO naming_issues(raw_file_id, server_label, path, issue_type, "
                    "severity, suggested_fix) VALUES (?, ?, ?, 'nested_dup_folder', 'info', ?)",
                    (raw_id, server_label, full_path, collapsed),
                )
                counts["nested_dup_folder"] += 1

            if len(full_path) >= 240:
                conn.execute(
                    "INSERT INTO naming_issues(raw_file_id, server_label, path, issue_type, "
                    "severity, suggested_fix) VALUES (?, ?, ?, 'long_path', 'warn', ?)",
                    (raw_id, server_label, full_path, "Use \\\\?\\ prefix or shorten folder names"),
                )
                counts["long_path"] += 1

            if "seson" in parent_path.lower() or "seazon" in parent_path.lower():
                conn.execute(
                    "INSERT INTO naming_issues(raw_file_id, server_label, path, issue_type, "
                    "severity, suggested_fix) VALUES (?, ?, ?, 'season_typo', 'info', ?)",
                    (raw_id, server_label, full_path, "Rename folder to S0X / Season X"),
                )
                counts["season_typo"] += 1

            if category != "video":
                continue

            stem = Path(file_name).stem
            if _BARE_NUMERIC_RE.match(normalize_arabic_title(stem)):
                conn.execute(
                    "INSERT INTO naming_issues(raw_file_id, server_label, path, issue_type, "
                    "severity, suggested_fix) VALUES (?, ?, ?, 'bare_numeric_ep', 'info', ?)",
                    (raw_id, server_label, full_path, "Use SxxEyy episode naming"),
                )
                counts["bare_numeric_ep"] += 1

            role = classify_content_role(file_name)
            norm_path = normalize_arabic_title(full_path)
            is_phone_lib = "مكتبة التلفونات" in full_path or "مكتبه التلفونات" in norm_path

            if size_bytes == 0:
                conn.execute(
                    "INSERT OR REPLACE INTO health_checks("
                    "raw_file_id, check_tier, status, error_detail, file_size_at, file_mtime_at"
                    ") VALUES (?, 1, 'CORRUPT_ZERO_BYTE', 'Zero-byte video file', ?, ?)",
                    (raw_id, size_bytes, mtime_unix),
                )
                conn.execute(
                    "INSERT INTO naming_issues(raw_file_id, server_label, path, issue_type, "
                    "severity, suggested_fix) VALUES (?, ?, ?, 'zero_byte', 'critical', ?)",
                    (raw_id, server_label, full_path, "Re-download or quarantine 0-byte file"),
                )
                counts["zero_byte"] += 1
            elif (
                size_bytes < TINY_VIDEO_THRESHOLD_BYTES
                and not is_phone_lib
                and role not in {"sample", "trailer"}
            ):
                conn.execute(
                    "INSERT OR REPLACE INTO health_checks("
                    "raw_file_id, check_tier, status, error_detail, file_size_at, file_mtime_at"
                    ") VALUES (?, 1, 'SUSPECT_TINY', 'Small video file under 5 MB', ?, ?)",
                    (raw_id, size_bytes, mtime_unix),
                )
                conn.execute(
                    "INSERT INTO naming_issues(raw_file_id, server_label, path, issue_type, "
                    "severity, suggested_fix) VALUES (?, ?, ?, 'tiny_size', 'warn', ?)",
                    (raw_id, server_label, full_path, "Inspect with ffprobe"),
                )
                counts["tiny_size"] += 1

            if size_bytes > 0:
                dup_groups[(file_name.casefold(), size_bytes)].append(row)

    for (name_low, sz), members in dup_groups.items():
        if len(members) < 2:
            continue
        group_key = f"name_size:{name_low}:{sz}"
        for idx, member in enumerate(members):
            conn.execute(
                "INSERT INTO duplicates(group_key, dup_type, raw_file_id, file_path, size_bytes, "
                "keep_candidate, reason, status) VALUES (?, 'exact_name_size', ?, ?, ?, ?, ?, "
                "'DETECTED')",
                (
                    group_key,
                    int(member["id"]),
                    str(member["full_path"]),
                    sz,
                    1 if idx == 0 else 0,
                    "Exact matching filename and byte size",
                ),
            )
            counts["exact_name_size_rows"] += 1
        counts["exact_name_size_groups"] += 1

    conn.commit()
    return dict(counts)


__all__ = [
    "classify_content_role",
    "decode_base36",
    "flag_tier1_anomalies",
    "import_snapshot_file",
    "import_snapshot_zip",
    "normalize_arabic_title",
    "normalize_win_compare_path",
    "parse_episode_nums",
    "parse_episode_range",
    "parse_season_num",
]
