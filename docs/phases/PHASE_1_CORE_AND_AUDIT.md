# PHASE_1_CORE_AND_AUDIT.md — المخطط التنفيذي التفصيلي للمرحلة 1 (الباقة 1: قراءة فقط 100%)
> **الهدف:** بناء نواة آمنة تقرأ `الجرد.zip`، تنظّف الأسماء والمواسم، تطابق المسلسلات والأفلام مع `TMDB / TVMaze / AniList`، وتصدر **`6 CSV` + `download_manager_report.md` مع `Zero-Omission Check`** — **صفر لمس لأي قرص في الاستراحة.**
> **الملفات المرجعية المرفقة للوكيل في كل جلسة:** `AGENTS.md` + `CONTRACTS.md` + `SCHEMA.md` فقط (تقليل الـ RAG!).

---

## الجلسة 1.1 — التأسيس وحرّاس الأمان + الثوابت والإعدادات والسجلات
**الملفات المطلوبة:**
1. `app/__init__.py`
2. `app/constants.py` *(مطابق للقسم 1 في `CONTRACTS.md` حرفياً)*
3. `app/config.py` *(يدعم `legacy_server` الافتراضي، `balanced`, `fast` + تحميل `.env` بدون تسريب أسرار)*
4. `app/logger.py` *(`RotatingFileHandler` بحد 5MB × 5 نسخ + سجل JSONL + دالة `mask_secret()`)*
5. `tests/test_safety_no_delete.py` *(فحص AST ساكن يمنع `os.remove`, `os.unlink`, `os.rmdir`, `shutil.rmtree`, `.unlink()`, `.rmdir()`, `Remove-Item`, `/MIR`, `/PURGE` داخل كل ملفات `app/`)*
6. `tests/test_no_stubs.py` *(يمنع `TODO`, `FIXME`, `NotImplementedError`, `Ellipsis`, `pass` الكسول داخل دوال غير مجرّدة، و`bare except`)*

**معيار القبول (Done):**
- `pytest -v tests/test_safety_no_delete.py tests/test_no_stubs.py` → `PASSED`.
- `ruff check app/ tests/` → صفر أخطاء.
- `git commit -m "phase1: scaffold, constants, config, logger, safety guards"`.

---

## الجلسة 1.2 — القاعدة المقاومة للانقطاع وطابور المهام (`schema.py` + `db.py`)
**الملفات المطلوبة:**
1. `app/schema.py` *(ينفّذ DDL الموجود في `SCHEMA.md` حرفياً لـ `istiraha.db` + `FTS5` + `unresolved.db` + `global_cache.db`)*
2. `app/db.py` *(ينفّذ التوقيعات الثابتة في `CONTRACTS.md`: `open_db(path, readonly=False)` بوضع `WAL` + `synchronous=FULL` + `cache_size=-16384` + `foreign_keys=ON` + `busy_timeout=10000`، دالة `wal_checkpoint()`، دوال `tasks`: `enqueue_task`, `claim_next_task`, `mark_task_done`, `mark_task_failed`, `recover_stale_tasks`)*
3. `tests/test_crash_resume.py` *(يحاكي بقاء 3 صفوف في `IN_PROGRESS` بعد انقطاع كهرباء، ويتحقق من إرجاعها لـ `PENDING` واستئنافها دون فقدان أي صف `DONE` + تحقق من `readonly=True` يرفض أي `INSERT`/`UPDATE`)*

**تفاصيل حرجة:**
- عند `readonly=True`: افتح عبر URI بصيغة `f"file:{db_path.as_posix()}?mode=ro"` مع `uri=True`.
- نفّذ `wal_checkpoint(TRUNCATE)` تلقائياً كل 500 عملية كتابة داخل دالة مساعدة.

**معيار القبول:** `pytest -v tests/test_crash_resume.py` → `PASSED` + `test_safety_no_delete.py` + `ruff` + `git commit`.

---

## الجلسة 1.3 — إدارة العملاء المعزولين (`clients_mgr.py`)
**الملفات المطلوبة:**
1. `app/clients_mgr.py` (`create_client`, `list_clients`, `backup_client_db`, `get_client_paths`)
2. `tests/test_clients_mgr.py`

**المواصفات:**
- `slug` آمن للمسارات فقط (`[a-z0-9_-]`).
- ينشئ داخل `clients/<slug>/`: `client.json`, `istiraha.db`, `unresolved.db`, `snapshots/`, `reports/`, `backups/`, `logs/`.
- النسخ الاحتياطي يتم بـ `sqlite3.Connection.backup()` الذرّي (آمن أثناء وجود WAL!).

**معيار القبول:** اختبار عزل عميلين + نسخة احتياطية قابلة للقراءة والتحقق.

---

## الجلسة 1.4 — محلّل `Snap2HTML` وتنظيف البنية الفوضوية (`parse_snapshots.py`)
**الملفات المطلوبة:**
1. `app/parse_snapshots.py` *(تنفيذ كامل للتوقيعات في `CONTRACTS.md`)*
2. `tests/test_arabic_paths.py`

**التفاصيل الدقيقة الإلزامية (مأخوذة من `الجرد.zip` الحقيقي):**
- فكّ `// [SNAPMETA]` (title, timestamp, numDirs, numFiles, bytes, appVersion).
- فكّ `// [SNAPDATA]`: كل سطر `p([...])` يُحلَّل بـ `json.loads`؛ العنصر `0` هو المجلد، العنصر `2` فهارس الأبناء مفصولة بـ `*`، العناصر `3..N` ملفات بصيغة `الاسم*الحجم_base36*تاريخ_base36` (مع تجاهل أي `dict` وصف الجذر).
- تحويل الحجم والتاريخ عبر `int(val, 36)` بأمان.
- تمييز مجلدات النظام (`$recycle.bin`, `system volume information`, `^found\.\d+$`) بـ `is_system_dir = 1` (تُسجَّل في `raw_snapshot` للمرجعية ولا تدخل في عدّ الفيديوهات أو التخطيط).
- **طيّ المجلدات الوسيطة والمتداخلة (`collapsed_path`):** مثال فعلي: `مسلسلات انمي L\مكتبة المسلسلات الانــمــــــي\مسلسلات انمي`، أو `Show/Show/Season 1`.
- **تنظيف عربي مرجعي (دون المساس بـ `full_path` الخام!):** إزالة `\u200e \u200f \u202a-\u202e \u2066-\u2069` والتطويل `ـ`، وتوحيد الهمزات والألف المقصورة والتاء المربوطة في `alias_norm` فقط.
- **قواعد المواسم والحلقات:**
  - `parse_season_num`: `Season 1`, `seson 1`, `S01`, `S1`, `الموسم الأول`, `الموسم الثاني`, `الجزء 3`, `موسم 4`.
  - `parse_episode_nums`: `S01E05`, `S01E05-E06`, `1.mp4`, `03.mkv`, `30 والاخيرة.mp4`, `EP12`.
- **كشف شذوذ المستوى 1 (`flag_tier1_anomalies`):**
  - `zero_byte` (`size_bytes == 0` في فيديو غير نظامي).
  - `tiny_size` (`size_bytes < 20 MB` مع استثناء أقسام مثل `مكتبة التلفونات` و`اغاني` و`صور`).
  - `exact_name_size` مكرر (لفيديوهات `> 10 MB`).
  - `nested_dup_folder`, `season_typo`, `bare_numeric_ep`, `bidi_chars`, `tatweel`, `long_path` (`len(full_path) > 220`), `old_codec` (`.rmvb`, `.flv`, `.3gp`).

**معيار القبول الحقيقي على `الجرد.zip`:**
- إثبات طباعة الأرقام الفعلية: **14** لقطة، **~360,975** ملفاً إجمالاً، **146,382** فيديو غير نظامي، **24** فيديو `0B` غير نظامي، **~517** مجموعة مكررة `name+size > 10MB`.

---

## الجلسة 1.5 — محرك المزوّدين والمطابقة (`matcher.py`)
**الملفات المطلوبة:**
1. `app/matcher.py` *(يقرأ `providers/tmdb.json`, `tvmaze.json`, `anilist.json` فقط — صفر روابط ثابتة داخل الكود!)*
2. `tests/test_matcher_fallback.py` *(باستخدام `httpx.MockTransport` — صفر إنترنت مطلوب في الاختبارات!)*

**التفاصيل الدقيقة:**
- لكل `media_section`: يحدد `search_provider`, `lists_provider`, `fallback_chain` من الإعدادات (`series_anime` يبدأ بـ `anilist` أو `tmdb` حسب الإعداد).
- `TMDB`: يرسل `append_to_response=alternative_titles,translations` في طلب واحد ويملأ `series_aliases` بكل اللغات (`ar`, `en`, `original`).
- `TVMaze`: يحترم حد السرعة `20 req / 10s` + `Exponential Backoff` على `429/5xx`.
- يكتب كل رد ناجح في `global_cache.db` (بدون أي مسار محلي!) مع `TTL` (`ended=30d`, `returning=3d`).
- **دمج الأسماء المزدوجة:** إذا تطابق مجلدان مختلفان (مثل `La Casa de Papel` و`Money Heist`) لنفس `tmdb_id`، يُربطان بنفس `series_id` وتُسجَّل الحلقات المكررة في `duplicates` بنوع `logical_tmdb_id`.
- **الحلقات الناقصة:** لا تُعلَّم الحلقة `is_present=0` كمطلوب تنزيلها إلا إذا كان `air_date` مضى فعلاً قبل تاريخ اليوم.
- **العزل الآمن:** أي عنوان بثقة أقل من `0.85` (أو تعادل غامض بين نتيجتين) يُرسل إلى **`unresolved.db`** ولا يدخل `series`.
- **استئناف عبر `tasks` table:** كل عنوان في `tasks (job_type='match')` — يتحمّل انقطاع الكهرباء والإنترنت!

**معيار القبول:** نجاح اختبارات Mock لـ `429 retry`، `fallback chain`، `La Casa / Money Heist merge`، و`unresolved isolation`.

---

## الجلسة 1.6 — مولّد التقارير والتحقق الصفري (`reporter.py`)
**الملفات المطلوبة:**
1. `app/reporter.py` *(يفتح `istiraha.db` حصراً بـ **`open_db(path, readonly=True)`**!)*
2. `tests/test_zero_omission.py`

**المخرجات الإلزامية في `clients/<slug>/reports/`:**
1. `summary_report.csv` (إحصاءات شاملة لكل سيرفر وقسم: المجلدات، الملفات، الفيديوهات، الحجم، النواقص، المكررات، التالف، الغامض).
2. `missing_episodes.csv` (المسلسل، السيرفر، الموسم، رقم الحلقة، عنوانها، `air_date`).
3. `duplicates_report.csv` (مجموعة التكرار، النوع، المسار، الحجم، مرشّح الإبقاء، سبب الترجيح).
4. `web_needed.csv` (من `unresolved.db` — أقرب 3 مرشحين ونسبة الثقة).
5. `naming_issues.csv` (كل مشاكل التسمية والأحجام `0B` والمجلدات المتداخلة وطول المسار).
6. `migration_plan_dry_run.csv` (مسارات `old_path` + `proposed_path` + `approved='NO'`).
7. **`download_manager_report.md`** (بث تدريجي `Streaming/Append`، دفعات `batch_01.md`, `batch_02.md`... بحد ~100 مسلسل للدفعة + فهرس رئيسي **`INDEX.md`**).
   - **نطاقات مضغوطة إلزامية للحلقات الناقصة:** مثال `S02E08–S02E12` بدلاً من 5 أسطر مكررة!
   - **`export_checkpoint.json` صغير (< 200 بايت):** يُكتب ذرّياً (`.tmp` → `fsync` → `os.replace`) ويضم فقط `last_series_id`, `rows_written`, `current_batch_file`.
   - **`Zero-Omission Check` إلزامي:** يتحقق أن عدد المسلسلات والحلقات المكتوب فعلياً داخل ملفات Markdown يساوي **100%** عدد الصفوف في استعلام SQLite — ويرفع `RuntimeError` عند فرق صف واحد!

**معيار القبول:** نجاح اختبار `test_zero_omission.py` (في الحالة السليمة وحالة إسقاط صف متعمّد!) + نجاح توليد التقارير الفعلية على **`الجرد.zip`**.


## تحديثات التحصين (v3.2.0)
- فتح جميع ملفات HTML/CSV/الترجمات بترميز **`utf-8-sig`** (للتعامل مع BOM وقراءة Excel العربي).
- حفظ `has_subtitle` لكل حلقة في `episodes` لكشف المسلسلات الأجنبية/الكورية/الأنمي التي بلا ترجمة.
- دعم `episode_end` (الحلقات المزدوجة مثل `S01E01-E02`) و`abs_episode_num` (الترقيم المطلق في الأنمي مثل `One Piece 001..1100`).
- إضافة اختبار `tests/test_fts_sync.py` لإثبات تحديث/إعادة بناء `series_fts` دون أخطاء.
