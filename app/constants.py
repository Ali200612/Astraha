"""Single source of truth for enums, extensions, and safety constants (CONTRACTS.md)."""

from __future__ import annotations

SUITE_VERSION: str = "3.2.0"
SCHEMA_VERSION: str = "3.2"

FILE_CATEGORIES: tuple[str, ...] = (
    "video",
    "audio",
    "image",
    "subtitle",
    "doc",
    "archive",
    "exe",
    "other",
)
CONTENT_TYPES: tuple[str, ...] = ("series", "movie", "movie_collection")
MEDIA_SECTIONS: tuple[str, ...] = (
    "foreign",
    "turkish",
    "korean",
    "arabic",
    "anime",
    "movies",
    "other",
)
SMART_STATUS: tuple[str, ...] = ("GREEN", "YELLOW", "RED", "UNKNOWN")
HEALTH_STATUS: tuple[str, ...] = (
    "OK",
    "CORRUPT_ZERO_BYTE",
    "CORRUPT_UNREADABLE",
    "SUSPECT_TRUNCATED",
    "SUSPECT_TINY",
    "CORRUPT_DECODE",
    "LOCKED",
)
TASK_STATUS: tuple[str, ...] = ("PENDING", "IN_PROGRESS", "DONE", "FAILED", "SKIPPED")
PLAN_ACTIONS: tuple[str, ...] = (
    "RENAME_IN_PLACE",
    "COPY_VERIFY_MOVE",
    "QUARANTINE_DUP",
    "SKIP_CONFLICT",
)
APPROVAL_VALUES: tuple[str, ...] = ("NO", "YES", "HOLD")
EXEC_STATUS: tuple[str, ...] = (
    "PENDING",
    "COPYING",
    "VERIFIED_TMP",
    "DONE",
    "DEFERRED_LOCKED",
    "FAILED",
    "SKIP_CONFLICT",
    "ROLLED_BACK",
)

SYSTEM_DIR_EXACT: frozenset[str] = frozenset({"$recycle.bin", "system volume information"})
SYSTEM_DIR_REGEX: str = r"^found\.\d+$"

VIDEO_EXTS: frozenset[str] = frozenset(
    {
        ".mp4",
        ".mkv",
        ".avi",
        ".flv",
        ".wmv",
        ".mov",
        ".ts",
        ".m4v",
        ".webm",
        ".mpg",
        ".mpeg",
        ".rmvb",
        ".3gp",
        ".vob",
        ".asf",
        ".divx",
        ".ogv",
    }
)
AUDIO_EXTS: frozenset[str] = frozenset(
    {".mp3", ".aac", ".flac", ".wav", ".ogg", ".m4a", ".wma", ".opus"}
)
IMAGE_EXTS: frozenset[str] = frozenset(
    {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".ico", ".tif", ".tiff"}
)
SUBTITLE_EXTS: frozenset[str] = frozenset({".srt", ".ass", ".ssa", ".sub", ".idx", ".vtt", ".sup"})
COMPANION_EXTS: frozenset[str] = frozenset(SUBTITLE_EXTS | {".nfo"})
DOC_EXTS: frozenset[str] = frozenset(
    {".txt", ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".csv", ".md", ".nfo", ".html", ".htm"}
)
ARCHIVE_EXTS: frozenset[str] = frozenset({".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".iso"})
EXE_EXTS: frozenset[str] = frozenset({".exe", ".msi", ".bat", ".cmd", ".ps1", ".dll", ".apk"})

ROBOCOPY_SUCCESS_MAX_CODE: int = 7  # 0..7 = SUCCESS, >=8 = FAILURE
DEFAULT_WAL_CHECKPOINT_INTERVAL: int = 500
DEFAULT_MATCH_CONFIDENCE_THRESHOLD: float = 0.85
DEFAULT_SAFETY_MARGIN_BYTES: int = 50 * 1024 * 1024 * 1024  # 50 GB
TINY_VIDEO_THRESHOLD_BYTES: int = 5 * 1024 * 1024  # 5 MB

PERFORMANCE_PROFILES: tuple[str, ...] = ("legacy_server", "balanced", "fast")
ERROR_SEVERITIES: tuple[str, ...] = ("INFO", "WARNING", "ERROR", "CRITICAL")
ERROR_STATUSES: tuple[str, ...] = ("OPEN", "RETRYING", "RESOLVED", "IGNORED")

# Characters stripped when normalizing titles/paths (raw_snapshot stays untouched).
BIDI_CONTROL_CHARS: str = "\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"
WIN_RESERVED_NAMES: frozenset[str] = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)

__all__ = [
    "APPROVAL_VALUES",
    "ARCHIVE_EXTS",
    "AUDIO_EXTS",
    "BIDI_CONTROL_CHARS",
    "COMPANION_EXTS",
    "CONTENT_TYPES",
    "DEFAULT_MATCH_CONFIDENCE_THRESHOLD",
    "DEFAULT_SAFETY_MARGIN_BYTES",
    "DEFAULT_WAL_CHECKPOINT_INTERVAL",
    "DOC_EXTS",
    "ERROR_SEVERITIES",
    "ERROR_STATUSES",
    "EXEC_STATUS",
    "EXE_EXTS",
    "FILE_CATEGORIES",
    "HEALTH_STATUS",
    "IMAGE_EXTS",
    "MEDIA_SECTIONS",
    "PERFORMANCE_PROFILES",
    "PLAN_ACTIONS",
    "ROBOCOPY_SUCCESS_MAX_CODE",
    "SCHEMA_VERSION",
    "SMART_STATUS",
    "SUBTITLE_EXTS",
    "SUITE_VERSION",
    "SYSTEM_DIR_EXACT",
    "SYSTEM_DIR_REGEX",
    "TASK_STATUS",
    "TINY_VIDEO_THRESHOLD_BYTES",
    "VIDEO_EXTS",
    "WIN_RESERVED_NAMES",
]
