# CONTRACTS.md — خريطة العقود والملكية الصفرية للتعارض (v3.2.0)
> **الغرض:** يُعطى هذا الملف للوكيل مع `AGENTS.md` و`SCHEMA.md` في بداية كل جلسة.
> يحتوي على **التوقيعات الثابتة للواجهات، الـ Enums الموحّدة، وملكية كل ملف** — فلا يحتاج الوكيل للبحث العشوائي (`RAG`) داخل آلاف الأسطر ولا يكتب أسماء دوال أو أعمدة متعارضة مع ملفات أخرى.

---

## 1. الثوابت والـ Enums الموحّدة (`app/constants.py` — المصدر الوحيد)
> يُمنع استخدام نصوص ثابتة عشوائية (`magic strings`) في باقي الملفات؛ يُستورد الكل من `app/constants.py`.

```python
FILE_CATEGORIES = ("video", "audio", "image", "subtitle", "doc", "archive", "exe", "other")
CONTENT_TYPES   = ("series", "movie", "movie_collection")
MEDIA_SECTIONS  = ("foreign", "turkish", "korean", "arabic", "anime", "movies", "other")
SMART_STATUS    = ("GREEN", "YELLOW", "RED", "UNKNOWN")
HEALTH_STATUS   = ("OK", "CORRUPT_ZERO_BYTE", "CORRUPT_UNREADABLE", "SUSPECT_TRUNCATED", "SUSPECT_TINY", "CORRUPT_DECODE", "LOCKED")
TASK_STATUS     = ("PENDING", "IN_PROGRESS", "DONE", "FAILED", "SKIPPED")
PLAN_ACTIONS    = ("RENAME_IN_PLACE", "COPY_VERIFY_MOVE", "QUARANTINE_DUP", "SKIP_CONFLICT")
APPROVAL_VALUES = ("NO", "YES", "HOLD")
EXEC_STATUS     = ("PENDING", "COPYING", "VERIFIED_TMP", "DONE", "DEFERRED_LOCKED", "FAILED", "SKIP_CONFLICT", "ROLLED_BACK")
SYSTEM_DIR_EXACT = frozenset({"$recycle.bin", "system volume information"})
SYSTEM_DIR_REGEX = r"^found\.\d+$"
VIDEO_EXTS = frozenset({".mp4",".mkv",".avi",".flv",".wmv",".mov",".ts",".m4v",".webm",".mpg",".mpeg",".rmvb",".3gp",".vob",".asf",".divx",".ogv"})
COMPANION_EXTS = frozenset({".srt",".ass",".ssa",".sub",".idx",".vtt",".sup",".nfo"})
SUBTITLE_EXTS = frozenset({".srt",".ass",".ssa",".sub",".idx",".vtt",".sup"})
ROBOCOPY_SUCCESS_MAX_CODE = 7  # 0..7 = SUCCESS, >=8 = FAILURE
```

---

## 2. خريطة ملكية الملفات (Single-Owner Boundary — لا تعارض بين ملفين)

| الملف | يملك (يسمح له بالكتابة/التنفيذ) | يعتمد على (Imports) | ممنوع عليه قطعياً |
| :--- | :--- | :--- | :--- |
| **`app/constants.py`** | الثوابت، الامتدادات، الـ Enums | لا شيء (Stdlib فقط) | أي منطق تشغيل أو I/O |
| **`app/config.py`** | تحميل الإعدادات وأوضاع الأداء (`legacy_server`/`balanced`/`fast`) | `constants` | لمس SQLite أو نظام الملفات خارج ملف الإعداد |
| **`app/logger.py`** | إعداد السجلات الدائرية + JSONL + إخفاء مفاتيح API | `config` | طباعة مفاتيح API أو أسرار |
| **`app/schema.py`** | أوامر DDL فقط لإنشاء الجداول والفهارس و`FTS5` | لا شيء (`sqlite3`) | أي منطق معالجة بيانات أو استعلامات أعمال |
| **`app/db.py`** | فتح اتصالات `WAL` + `cache_size=-16384` + `tasks` queue + `wal_checkpoint` | `schema`, `constants` | أي منطق API أو Parsing |
| **`app/clients_mgr.py`** | إنشاء/تبديل/نسخ احتياطي لـ `clients/<slug>/` | `db`, `config` | خلط بيانات عميلين |
| **`app/parse_snapshots.py`** | فك Base-36 من `Snap2HTML`/`.zip` + تنظيف عربي + استخراج مواسم/حلقات | `db`, `constants`, `logger` | أي طلب إنترنت أو تعديل على الأقراص |
| **`app/matcher.py`** | قراءة `providers/*.json` + مطابقة + `global_cache.db` + عزل `unresolved.db` | `db`, `config`, `constants`, `logger` | تعديل `raw_snapshot` أو حذف صفوف |
| **`app/health_check.py`** | `S.M.A.R.T.` (`smartctl`) + `ffprobe` المدة/الترويسة + `-sseof -1` | `db`, `config`, `constants`, `logger` | تعديل/نقل/حذف أي ملف فيديو |
| **`app/watchdog.py`** | مراقبة `CPU/RAM/Disk/Net/Free/WAL` وإرجاع قرار (`OK`/`THROTTLE`/`PAUSE`/`STOP`) | `config`, `logger` | تنفيذ عمليات نقل أو حذف |
| **`app/reporter.py`** | `6 CSV` + بث `download_manager_report.md` + `INDEX.md` + `Zero-Omission Check` | `db` (`?mode=ro` فقط), `constants` | أي كتابة داخل `istiraha.db` |
| **`app/planner.py`** | `--source-root` + عرض التفرعات وأحجامها + تعيين الأقراص + `migration_plan` (`approved='NO'`) | `db`, `constants`, `logger` | تنفيذ أي عملية نقل فعلية على القرص |
| **`app/shortcuts.py`** | إنشاء وتحديث اختصارات `UNC .lnk` + جدول `cross_links` | `db`, `logger` | استخدام `Junction`/`Symlink` أو حروف أقراص |
| **`app/error_tracker.py`** | تسجيل وتجميع وحل الأخطاء داخل `error_events` (مع `commit` اختياري للدفعات) | `db`, `constants` | حذف صفوف أخطاء أو إنشاء DDL منفصل خارج `schema.py` |
| **`app/preflight.py`** | فحص الصلاحيات والمساحات والـ `Quota` والتصادمات و`SMART` قبل التنفيذ | `error_tracker`, `constants` | تعديل ملفات الوسائط أو مضاعفة هامش الأمان |
| **`app/executor.py`** | تنفيذ صفوف `approved='YES'` فقط (`os.replace` / `Robocopy`) + `PAUSE.flag` + `rollback_log` + `--verify` | `db`, `watchdog`, `shortcuts`, `logger` | أي أمر حذف أصلي أو تجاوز `approved='YES'` |
| **`app/cli.py`** | ربط الأوامر وتمرير المعاملات للموديولات | جميع الموديولات | وضع منطق أعمال داخل `cli.py` |

---

## 3. التوقيعات الثابتة للدوال الأساسية (Stable Public Signatures)

```python
# app/db.py
def open_db(db_path: Path, readonly: bool = False) -> sqlite3.Connection: ...
def wal_checkpoint(conn: sqlite3.Connection) -> None: ...
def enqueue_task(conn: sqlite3.Connection, job_type: str, payload_ref: str) -> int: ...
def claim_next_task(conn: sqlite3.Connection, job_type: str) -> tuple[int, str] | None: ...
def mark_task_done(conn: sqlite3.Connection, task_id: int) -> None: ...
def mark_task_failed(conn: sqlite3.Connection, task_id: int, error: str) -> None: ...
def recover_stale_tasks(conn: sqlite3.Connection, job_type: str) -> int: ...

# app/clients_mgr.py
def create_client(base_dir: Path, slug: str, display_name: str) -> Path: ...
def list_clients(base_dir: Path) -> list[dict]: ...
def backup_client_db(client_dir: Path, tag: str) -> Path: ...

# app/parse_snapshots.py
def decode_base36(value: str) -> int: ...
def normalize_arabic_title(text: str) -> str: ...
def parse_season_num(folder_name: str) -> int | None: ...
def parse_episode_nums(file_name: str) -> list[int]: ...
def import_snapshot_file(conn: sqlite3.Connection, html_or_bytes: str | bytes, source_file: str) -> int: ...
def import_snapshot_zip(conn: sqlite3.Connection, zip_path: Path) -> list[int]: ...
def flag_tier1_anomalies(conn: sqlite3.Connection, snapshot_id: int) -> dict[str, int]: ...

# app/matcher.py
def load_provider_config(provider_path: Path) -> dict: ...
def match_series_batch(istiraha_conn: sqlite3.Connection, unresolved_conn: sqlite3.Connection, cache_conn: sqlite3.Connection, section: str) -> dict[str, int]: ...

# app/health_check.py
def collect_smart_baseline(conn: sqlite3.Connection, server_label: str, disk_paths: list[str]) -> list[dict]: ...
def probe_video_file(file_path: Path, ffprobe_bin: Path, check_eof: bool = False) -> dict: ...

# app/watchdog.py
class WatchdogDecision(str):  # "OK" | "THROTTLE" | "PAUSE" | "STOP"
def check_resources(limits: dict, target_drive: Path, wal_path: Path | None = None) -> dict: ...

# app/reporter.py
def export_all_csvs(db_path: Path, out_dir: Path) -> dict[str, int]: ...
def export_download_manager_md(db_path: Path, out_dir: Path, batch_size: int = 100) -> dict[str, int]: ...
def verify_zero_omission(expected_count: int, written_count: int, report_name: str) -> None: ...  # Raises RuntimeError on mismatch

# app/planner.py
def discover_branches(conn: sqlite3.Connection, source_root: str) -> list[dict]: ...
def build_migration_plan(conn: sqlite3.Connection, source_root: str, drive_assignments: dict[str, str], safety_margin_bytes: int) -> dict[str, int]: ...

# app/executor.py
def execute_approved_batch(conn: sqlite3.Connection, batch_id: str, stop_at: str | None = None, pause_flag: Path | None = None) -> dict[str, int]: ...
def verify_batch(conn: sqlite3.Connection, batch_id: str) -> dict[str, int]: ...
def rollback_batch(conn: sqlite3.Connection, batch_id: str) -> dict[str, int]: ...

# app/shortcuts.py
def create_unc_shortcut(link_path: Path, target_unc: str) -> None: ...
def sync_cross_links(conn: sqlite3.Connection) -> dict[str, int]: ...

# app/error_tracker.py
def record_error(conn: sqlite3.Connection, *, module: str, error_code: str, message: str, severity: str = "ERROR", batch_id: str | None = None, target_path: str | None = None, drive_label: str | None = None, suggested_action: str | None = None, auto_commit: bool = True) -> int: ...  # Reopening RESOLVED clears both resolved_at AND resolution_note
def resolve_error(conn: sqlite3.Connection, error_id: int, note: str = "") -> bool: ...
def list_errors(conn: sqlite3.Connection, *, status: str | None = "OPEN", severity: str | None = None, batch_id: str | None = None, limit: int = 200) -> list: ...
def summarize_errors(conn: sqlite3.Connection, batch_id: str | None = None) -> dict[str, int]: ...

# app/preflight.py
def compute_storage_report(target, planned_bytes: int, largest_single_file_bytes: int): ...  # Single safety_margin deduction (no double margin!); WARNING threshold is configurable warning_buffer_bytes (e.g. 10% of quota/free), NOT safety_margin_bytes again
def run_preflight_checks(conn: sqlite3.Connection, *, batch_id: str, targets: dict, planned_moves: list, check_write_probe: bool = True, quarantine_root_by_drive: dict | None = None): ...  # Exempt case-only RENAME_IN_PLACE from dest.exists() collision; pass expected_volume_serial to SMART lookup; classify error codes explicitly (not by Arabic substring matching)

# v3.2.0 Hardening Signatures
def normalize_win_compare_path(path: str) -> str: ...  # casefold + strip trailing dots/spaces + strip \\?\
def parse_episode_range(file_name: str) -> tuple[int | None, int | None, int | None, bool]: ...  # (season, ep_start, ep_end, is_absolute)
def rebuild_series_fts(conn: sqlite3.Connection) -> int: ...
def find_companion_files(video_path: Path) -> list[Path]: ...
def run_robocopy_safe(src_dir: Path, dst_dir: Path, file_name: str, ipg_ms: int = 0) -> dict: ...  # ok = returncode <= 7
```

---

## 4. قاعدة تقليل الـ RAG في أي جلسة (Context Minimalism Rule)
لكي ينفّذ الوكيل وحدة كاملة (**500 إلى 1,000 سطر**) بدقة عالية دون البحث في كل ملفات المشروع:
1. ارفق في الجلسة **3 ملفات مرجعية فقط**: `AGENTS.md` + `CONTRACTS.md` + `SCHEMA.md` (أقل من `500` سطر إجمالاً!).
2. اذكر في الطلب **اسم وحدة واحدة فقط** من جدول الملكية أعلاه (مع اختبارها في `tests/`).
3. عند الحاجة لتكامل مع ملف آخر، يعتمد الوكيل **على التوقيع المكتوب في القسم 3 فقط** — لا يعيد قراءة الملف الآخر إلا عند ظهور خطأ فعلي في `pytest`.
