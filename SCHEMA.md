# SCHEMA.md — مخطط قواعد البيانات المعتمد (v3.2.0 — SQLite 3 + WAL + FTS5)
> يُمنع تغيير أسماء الجداول أو الأعمدة الحرجة دون تحديث هذا الملف وإضافة `schema_version` جديدة.
> **الإعدادات الإلزامية لكل اتصال (`db.py`):**
> ```sql
> PRAGMA journal_mode = WAL;
> PRAGMA synchronous = FULL;
> PRAGMA foreign_keys = ON;
> PRAGMA busy_timeout = 10000;
> PRAGMA cache_size = -16384;  -- سقف كاش 16 MB
> ```

---

> **ملاحظة `STRICT` (SQLite 3.37+ — من `sqlite-ops`):**
> يُنصح بإضافة `STRICT` في نهاية تعريف الجداول العادية الجديدة عند التنفيذ في `app/schema.py` (مثل `CREATE TABLE ... (...) STRICT;`) لمنع خلط الأنواع الصامت (مثل إدخال نص في عمود رقمي). **استثناء:** جدول البحث النصي `series_fts` (`VIRTUAL TABLE ... USING fts5(...)`) لا يدعم `STRICT`.

## 1. القاعدة الرئيسية المعزولة لكل عميل: `clients/<slug>/istiraha.db`

### 1.1 جدول إدارة الإصدارات والإعدادات (`schema_meta`, `settings`)
```sql
CREATE TABLE IF NOT EXISTS schema_meta (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL,
    updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS settings (
    scope       TEXT NOT NULL,              -- 'general' | 'providers' | 'performance' | 'health' | 'reports' | 'routing'
    key         TEXT NOT NULL,
    value_json  TEXT NOT NULL,
    updated_at  TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (scope, key)
);
```

### 1.2 جدول اللقطات (`snapshots`) وجدول المسارات الأصلية الثابت (`raw_snapshot`)
> **`raw_snapshot` ثابت لا يُعدَّل ولا يُحذف منه أبداً (Immutable).**
```sql
CREATE TABLE IF NOT EXISTS snapshots (
    snapshot_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    server_label    TEXT NOT NULL,          -- '\\Server\G'
    source_file     TEXT NOT NULL,          -- 'Server G.html'
    tool_version    TEXT,                   -- 'Snap2HTML 2.52'
    taken_at        TEXT NOT NULL,          -- ISO-8601
    num_dirs        INTEGER NOT NULL DEFAULT 0,
    num_files       INTEGER NOT NULL DEFAULT 0,
    total_bytes     INTEGER NOT NULL DEFAULT 0,
    file_sha256     TEXT,
    imported_at     TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS raw_snapshot (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    snapshot_id     INTEGER NOT NULL REFERENCES snapshots(snapshot_id),
    server_label    TEXT NOT NULL,
    full_path       TEXT NOT NULL,          -- المسار الخام الأصلي كما وُجد في اللقطة
    parent_path     TEXT NOT NULL,
    file_name       TEXT NOT NULL,
    ext             TEXT NOT NULL DEFAULT '',
    size_bytes      INTEGER NOT NULL,       -- مفكوك من Base-36
    mtime_unix      INTEGER NOT NULL,       -- مفكوك من Base-36
    category        TEXT NOT NULL CHECK (category IN ('video','audio','image','subtitle','doc','archive','exe','other')),
    is_system_dir   INTEGER NOT NULL DEFAULT 0, -- 1 لـ $RECYCLE.BIN / System Volume Information / found.*
    root_section    TEXT,                   -- اسم القسم الرئيسي بعد الجذر
    collapsed_path  TEXT                    -- المسار بعد طيّ المجلدات المتداخلة (مرجعي فقط)
);

CREATE INDEX IF NOT EXISTS idx_raw_snap_cat     ON raw_snapshot(snapshot_id, category, is_system_dir);
CREATE INDEX IF NOT EXISTS idx_raw_snap_parent  ON raw_snapshot(parent_path);
CREATE INDEX IF NOT EXISTS idx_raw_snap_name_sz ON raw_snapshot(lower(file_name), size_bytes);

-- حماية صلبة لجدول raw_snapshot (INSERT-only)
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
```

### 1.3 جداول الأعمال والأسماء البديلة والحلقات (`series`, `series_aliases`, `episodes`)
```sql
CREATE TABLE IF NOT EXISTS series (
    series_id           INTEGER PRIMARY KEY AUTOINCREMENT,
    content_type        TEXT NOT NULL CHECK (content_type IN ('series','movie','movie_collection')),
    canonical_title     TEXT NOT NULL,
    original_title      TEXT,
    arabic_title        TEXT,
    media_section       TEXT,               -- 'foreign' | 'turkish' | 'korean' | 'arabic' | 'anime' | 'movies'
    tmdb_id             INTEGER,
    tvmaze_id           INTEGER,
    anilist_id          INTEGER,
    collection_id       INTEGER,            -- لسلاسل الأفلام في TMDB
    status              TEXT,               -- 'Returning Series' | 'Ended' | 'Canceled' | 'Released'
    first_air_year      INTEGER,
    expected_seasons    INTEGER,
    expected_episodes   INTEGER,
    next_episode_date   TEXT,
    vote_average        REAL,
    primary_provider    TEXT,               -- 'tmdb' | 'tvmaze' | 'anilist'
    match_confidence    REAL NOT NULL DEFAULT 0.0,
    last_synced_at      TEXT
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_series_tmdb    ON series(content_type, tmdb_id)    WHERE tmdb_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_series_tvmaze  ON series(content_type, tvmaze_id)  WHERE tvmaze_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_series_anilist ON series(content_type, anilist_id) WHERE anilist_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS series_aliases (
    alias_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    series_id       INTEGER NOT NULL REFERENCES series(series_id),
    alias_text      TEXT NOT NULL,
    alias_norm      TEXT NOT NULL,          -- بعد التطبيع العربي/الرموز
    lang            TEXT,                   -- 'ar' | 'en' | 'es' | 'ja' | ...
    source          TEXT NOT NULL           -- 'tmdb' | 'tvmaze' | 'anilist' | 'local_folder'
);
CREATE INDEX IF NOT EXISTS idx_alias_norm ON series_aliases(alias_norm);

-- جدول FTS5 للبحث الفوري (إلزامي: تطبيع النصوص العربية عبر normalize_arabic_title قبل الإدخال وقبل MATCH)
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
    air_date        TEXT,                   -- لا تُحسب الحلقة ناقصة إلا إذا مضى هذا التاريخ
    expected_mins   INTEGER,
    is_present      INTEGER NOT NULL DEFAULT 0, -- 1=موجود، 0=ناقص
    episode_end     INTEGER,                -- للحلقات المزدوجة مثل S01E01-E02
    abs_episode_num INTEGER,                -- للترقيم المطلق في الأنمي الطويل (One Piece 001..1100)
    is_double_ep    INTEGER NOT NULL DEFAULT 0,
    has_subtitle    INTEGER NOT NULL DEFAULT 0, -- 1 إذا وُجد ملف ترجمة مرافق
    quality_tag     TEXT,                   -- '1080p' | '720p' | '480p' | 'unknown'
    size_bytes      INTEGER,
    current_path    TEXT
);
-- فهارس فريدة جزئية تعالج ثغرة NULL في SQLite!
CREATE UNIQUE INDEX IF NOT EXISTS uq_ep_present ON episodes(series_id, season_num, episode_num, raw_file_id) WHERE raw_file_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_ep_missing ON episodes(series_id, season_num, episode_num) WHERE raw_file_id IS NULL;
CREATE INDEX IF NOT EXISTS idx_ep_key     ON episodes(series_id, season_num, episode_num);
CREATE INDEX IF NOT EXISTS idx_ep_missing ON episodes(is_present, air_date);
```

### 1.4 جداول المكررات ومشاكل التسمية (`duplicates`, `naming_issues`)
```sql
CREATE TABLE IF NOT EXISTS duplicates (
    dup_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    group_key       TEXT NOT NULL,          -- 'tmdb:1234:S01E05' أو 'name_size:ep1.mp4:166812829'
    dup_type        TEXT NOT NULL,          -- 'exact_name_size' | 'logical_tmdb_id' | 'alias_folder' | 'hash_match'
    raw_file_id     INTEGER REFERENCES raw_snapshot(id),
    series_id       INTEGER REFERENCES series(series_id),
    file_path       TEXT NOT NULL,
    size_bytes      INTEGER NOT NULL,
    keep_candidate  INTEGER NOT NULL DEFAULT 0, -- 1=النسخة المقترح بقاؤها، 0=مرشح للحجر
    reason          TEXT,
    status          TEXT NOT NULL DEFAULT 'DETECTED' -- 'DETECTED' | 'APPROVED_QUARANTINE' | 'QUARANTINED' | 'IGNORED'
);

CREATE TABLE IF NOT EXISTS naming_issues (
    issue_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    raw_file_id     INTEGER REFERENCES raw_snapshot(id),
    server_label    TEXT NOT NULL,
    path            TEXT NOT NULL,
    issue_type      TEXT NOT NULL,          -- 'nested_dup_folder' | 'season_typo' | 'bare_numeric_ep' | 'bidi_chars' | 'tatweel' | 'long_path' | 'tiny_size' | 'zero_byte' | 'old_codec'
    severity        TEXT NOT NULL,          -- 'info' | 'warn' | 'critical'
    suggested_fix   TEXT,
    detected_at     TEXT NOT NULL DEFAULT (datetime('now'))
);
```

### 1.5 جداول الفحص الصحي (`disk_health_logs`, `health_checks`)
```sql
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
);

CREATE TABLE IF NOT EXISTS health_checks (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    raw_file_id     INTEGER NOT NULL REFERENCES raw_snapshot(id),
    check_tier      INTEGER NOT NULL,       -- 1=snapshot | 2=ffprobe/sseof | 3=full_decode
    status          TEXT NOT NULL CHECK (status IN ('OK','CORRUPT_ZERO_BYTE','CORRUPT_UNREADABLE','SUSPECT_TRUNCATED','SUSPECT_TINY','CORRUPT_DECODE','LOCKED')),
    duration_sec    REAL,
    expected_sec    REAL,
    width           INTEGER,
    height          INTEGER,
    codec_video     TEXT,
    codec_audio     TEXT,
    bitrate_bps     INTEGER,
    eof_check_ok    INTEGER,                -- 1=نجح -sseof -1، 0=فشل، NULL=لم يُفحص
    error_detail    TEXT,
    file_size_at    INTEGER NOT NULL,
    file_mtime_at   INTEGER NOT NULL,
    checked_at      TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (raw_file_id, check_tier)
);
```

### 1.6 جداول التخطيط، الطابور المقاوم للانقطاع، الاختصارات، والتراجع
```sql
-- طابور المهام العام المقاوم للانقطاع عند 89%
CREATE TABLE IF NOT EXISTS tasks (
    task_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    job_type        TEXT NOT NULL,          -- 'match' | 'probe' | 'export' | 'move' | 'verify'
    payload_ref     TEXT NOT NULL,          -- رقم الصف/المعرف المرتبط
    status          TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','IN_PROGRESS','DONE','FAILED','SKIPPED')),
    attempts        INTEGER NOT NULL DEFAULT 0,
    last_error      TEXT,
    updated_at      TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(job_type, status, task_id);

-- خطة الترحيل المقترحة (لا تُنفَّذ إلا إذا approved='YES')
CREATE TABLE IF NOT EXISTS migration_plan (
    plan_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id        TEXT,
    raw_file_id        INTEGER REFERENCES raw_snapshot(id),
    companion_group_id TEXT,                -- لربط ملفات الترجمة/البوسترات/NFO بالفيديو أثناء النقل
    is_companion       INTEGER NOT NULL DEFAULT 0,
    scope_tag          TEXT,                -- مثال: 'anime_ongoing' | 'Server01/D'
    action          TEXT NOT NULL CHECK (action IN ('RENAME_IN_PLACE','COPY_VERIFY_MOVE','QUARANTINE_DUP','SKIP_CONFLICT')),
    old_path        TEXT NOT NULL,          -- المسار الأصلي محفوظ دائماً
    target_drive    TEXT,                   -- '\\Server01\F'
    proposed_path   TEXT NOT NULL,
    size_bytes      INTEGER NOT NULL,
    reason          TEXT NOT NULL,
    approved        TEXT NOT NULL DEFAULT 'NO' CHECK (approved IN ('NO','YES','HOLD')),
    exec_status     TEXT NOT NULL DEFAULT 'PENDING' CHECK (exec_status IN ('PENDING','COPYING','VERIFIED_TMP','DONE','DEFERRED_LOCKED','FAILED','SKIP_CONFLICT','ROLLED_BACK')),
    source_hash     TEXT,
    dest_hash       TEXT,
    error_message   TEXT,
    quarantine_exp  TEXT,                   -- تاريخ انتهاء الحجر (30/60 يوماً)
    updated_at      TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_plan_exec ON migration_plan(approved, exec_status, plan_id);

-- سجل المسارات التاريخي (للبحث بأي مسار قديم حتى بعد النقل)
CREATE TABLE IF NOT EXISTS path_history (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    raw_file_id     INTEGER REFERENCES raw_snapshot(id),
    old_path        TEXT NOT NULL,
    new_path        TEXT NOT NULL,
    moved_at        TEXT NOT NULL DEFAULT (datetime('now')),
    batch_id        TEXT
);

-- سجل التراجع الكامل (Rollback) القابل للتدقيق من أي مهندس مستقل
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
);

-- الاختصارات المتبادلة بين الهاردات (UNC .lnk)
CREATE TABLE IF NOT EXISTS cross_links (
    link_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    branch_name     TEXT NOT NULL,          -- 'أنمي مكتمل ومدبلج'
    link_file_path  TEXT NOT NULL,          -- '\\Server\F\أنمي\تابع — أنمي مكتمل ومدبلج.lnk'
    target_unc_path TEXT NOT NULL,          -- '\\Server01\K\Anime_Completed_Dubbed'
    status          TEXT NOT NULL DEFAULT 'PLANNED', -- 'PLANNED' | 'ACTIVE' | 'BROKEN'
    updated_at      TEXT NOT NULL DEFAULT (datetime('now'))
);
```

### 1.7 جدول تتبع الأخطاء المركزي (`error_events` — داخل `istiraha.db`)
> يُنشأ ضمن `init_istiraha_db()` نفسها وليس في مخطط منفصل، لمنع خطأ `no such table: error_events`.
```sql
CREATE TABLE IF NOT EXISTS error_events (
    error_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    fingerprint      TEXT NOT NULL UNIQUE,
    module           TEXT NOT NULL,
    error_code       TEXT NOT NULL,
    severity         TEXT NOT NULL CHECK (severity IN ('INFO', 'WARNING', 'ERROR', 'CRITICAL')),
    status           TEXT NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'RETRYING', 'RESOLVED', 'IGNORED')),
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
);
CREATE INDEX IF NOT EXISTS idx_err_status_sev ON error_events(status, severity, last_seen_at);
CREATE INDEX IF NOT EXISTS idx_err_batch      ON error_events(batch_id, status);
```

---

## 2. قاعدة الحالات الغامضة المعزولة: `clients/<slug>/unresolved.db`
```sql
CREATE TABLE IF NOT EXISTS unresolved_items (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    raw_parent_path TEXT NOT NULL,
    folder_name     TEXT NOT NULL,
    media_section   TEXT,
    video_count     INTEGER NOT NULL DEFAULT 0,
    total_bytes     INTEGER NOT NULL DEFAULT 0,
    top_candidates  TEXT,                   -- JSON بأقرب 3 نتائج من المزوّدين مع نسبة الثقة
    reason          TEXT NOT NULL,          -- 'no_match' | 'low_confidence' | 'ambiguous_tie' | 'api_error'
    manual_tmdb_id  INTEGER,                -- يُملأ يدوياً عند المراجعة للدمج لاحقاً في istiraha.db
    resolved        INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);
```

---

## 3. قاعدة الكاش العالمي المشترك: `global_cache.db`
> **تحوي بيانات أعمال عالمية فقط — صفر بيانات عملاء أو مسارات محلية.**
```sql
CREATE TABLE IF NOT EXISTS provider_cache (
    provider_id     TEXT NOT NULL,          -- 'tmdb' | 'tvmaze' | 'anilist'
    endpoint_key    TEXT NOT NULL,          -- 'tv:1396:full' أو 'search:money heist'
    response_json   TEXT NOT NULL,
    http_status     INTEGER NOT NULL,
    fetched_at      TEXT NOT NULL DEFAULT (datetime('now')),
    expires_at      TEXT NOT NULL,
    PRIMARY KEY (provider_id, endpoint_key)
);
CREATE INDEX IF NOT EXISTS idx_cache_exp ON provider_cache(expires_at);
```
