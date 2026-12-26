# TASKS.md — خارطة التنفيذ المرحلية ومعايير القبول (v3.2.0)
> **القاعدة الذهبية:** مهمّة واحدة فقط في كل جلسة (`Kilo Code` / `Cline` / `Task`).
> لا يُنتقَل للمهمة التالية قبل تحقق كل بنود **"معيار القبول (Done)"** وعمل **`git commit`**.


## قالب البدء الجاهز لكل جلسة في Kilo Code
> افتح جلسة جديدة لكل مهمة، وأرفق **`CONTRACTS.md` + `SCHEMA.md` + ملف المرحلة الحالية فقط** (`AGENTS.md` يُقرأ تلقائياً):
```text
التزم حرفياً بـ AGENTS.md وCONTRACTS.md وSCHEMA.md وملف المرحلة المرفق فقط.
المهمة الحالية الوحيدة: [اكتب رقم واسم Task واحدة هنا]
1) اطبع عقد الخطوة (4 أسطر) + إجابات RISK_CHECKLIST.md الأربعة قبل كتابة أي كود.
2) اتبع TDD: اكتب اختبار pytest يغطي الحالات الحدية أولاً وتأكد من فشله (RED)، ثم اكتب أقل كود كامل (صفر TODO/pass/stubs) ينجحه (GREEN).
3) لا تلمس أي ملف خارج نطاق هذه المهمة ولا تضف أي ميزات مؤجلة.
4) اختم بناتج التشغيل الفعلي لـ pytest وtest_safety_no_delete.py وtest_no_stubs.py وruff check فقط.
```

## المهارات المقترحة داخل `.kilo/skills/<skill-name>/SKILL.md`
- **كل المراحل:** `test-driven-development`, `systematic-debugging`
- **المرحلة 1:** `sqlite-ops`
- **قبل اعتماد `executor.py` و`app/web/server.py`:** `code-review-skill`, `security-review`

---

## المرحلة 0 — التأسيس والحراسة (يوم 1)
- [ ] **Task 0.1 — تهيئة المشروع وأدوات الحراسة**
  - إنشاء هيكل المجلدات (`app/`, `providers/`, `tests/`, `clients/`, `bin/`).
  - إنشاء `pyproject.toml` (متضمناً `[tool.setuptools.packages.find]` بـ `include = ["app*"]`), `requirements.txt` (تشغيل فقط), `requirements-dev.txt` (تطوير: `pytest`/`ruff`/`mypy`), `.env.example`, `.gitignore`, والاعتماد على `AGENTS.md` كمصدر واحد للقواعد.
  - إنشاء **`tests/test_safety_no_delete.py`** (يفحص `ast.ImportFrom`, `os.system`, `eval/exec`, والأعلام بدون حساسية لحالة الأحرف) و**`tests/test_no_stubs.py`**.
  - **Done:** `pytest tests/test_safety_no_delete.py` ينجح + `ruff check` نظيف.

- [ ] **Task 0.2 — الإعدادات والسجلات (`config.py`, `logger.py`)**
  - أوضاع الأداء الثلاثة (`legacy_server` افتراضي / `balanced` / `fast`).
  - `RotatingFileHandler` + سجل JSONL منظم + إخفاء مفاتيح API في السجلات.
  - **Done:** اختبار وحدة يتحقق من تحميل الأوضاع وإخفاء الأسرار.

---

## المرحلة 1 — النواة وقراءة اللقطة (الباقة 1 — قراءة فقط 100%)
- [ ] **Task 1.1 — القواعد وطابور المهام (`schema.py`, `db.py`)**
  - إنشاء `istiraha.db` (متضمناً `error_events`, `CHECK` constraints, و`Triggers` لمنع تعديل/حذف `raw_snapshot`), `unresolved.db`, و`global_cache.db` وفق `SCHEMA.md` حرفياً.
  - تفعيل `WAL` + `synchronous=FULL` + `cache_size=-16384` + دالة `wal_checkpoint(TRUNCATE)`.
  - دوال `tasks` (`enqueue`, `claim_next`, `mark_done`, `recover_stale_in_progress`).
  - **Done:** `tests/test_crash_resume.py` يثبت استعادة صف `IN_PROGRESS` بعد محاكاة انقطاع.

- [ ] **Task 1.1b — متتبّع الأخطاء المركزي (`app/error_tracker.py`)**
  - تنفيذ التوقيعات المحدَّثة في `CONTRACTS.md` فوق جدول `error_events` داخل `istiraha.db`.
  - دعم `auto_commit=False` للدفعات وتصفير `resolution_note` عند إعادة فتح خطأ `RESOLVED`.
  - **Done:** اختبار تكرار البصمة + الإغلاق + إعادة الفتح + `auto_commit=False`.

- [ ] **Task 1.2 — إدارة العملاء (`clients_mgr.py`)**
  - إنشاء مجلد عميل معزول (`clients/<slug>/`) مع `client.json`, `snapshots/`, `reports/`, `backups/`, `logs/`.
  - نسخة احتياطية ذرّية لقاعدة `istiraha.db` باستخدام `sqlite3.Connection.backup()`.
  - **Done:** اختبار عزل كامل بين عميلين وهميين + استعادة من النسخة الاحتياطية.

- [ ] **Task 1.3 — محلّل `Snap2HTML` (`parse_snapshots.py`)**
  - فكّ Base-36 من `// [SNAPMETA]` و`// [SNAPDATA]` داخل ملفات HTML أو `.zip`.
  - استثناء `$RECYCLE.BIN`, `System Volume Information`, `found.*` مع تسجيلها بـ `is_system_dir=1`.
  - طيّ المجلدات المتداخلة المكررة + تنظيف التطويلات والمحارف المخفية (مع إبقاء `full_path` الخام ثابتاً).
  - تطبيع المواسم (`seson 1`, `S01`, `الموسم الأول`) + استخراج الحلقات المرقّمة المجرّدة (`1.mp4..12.mp4`).
  - كشف `0B`، الشاذ حجماً (باستثناء `مكتبة التلفونات`)، و`exact_name_size` المكرر.
  - **Done:** تشغيل فعلي على **`الجرد.zip`**: إثبات استيعاب الـ `14` قرصاً (`~360,975` ملفاً، `24` فيديو `0B` غير نظامي) دون استهلاك ذاكرة عالٍ + نجاح `tests/test_arabic_paths.py`.

---

## المرحلة 2 — المزوّدون والمطابقة وإنتاج التقارير (اكتمال الباقة 1)
- [ ] **Task 2.1 — ملفات المزوّدين الخارجية (`providers/*.json`)**
  - إنشاء `tmdb.json` (مع `append_to_response=alternative_titles,translations`)، `tvmaze.json` (`20 req / 10s`)، و`anilist.json`.
  - **Done:** اختبار تحميل القوالب والتحقق من صلاحية `field_mapping` باستخدام ردود JSON وهمية.

- [ ] **Task 2.2 — محرك المطابقة والكاش (`matcher.py`)**
  - ربط `search_provider`, `lists_provider`, و`fallback_chain` لكل نوع محتوى.
  - تخزين الردود في `global_cache.db` (مع `TTL`) + `Exponential Backoff + Retry`.
  - دمج الأسماء المزدوجة (`La Casa de Papel` / `Money Heist`) عبر `TMDB ID` + `series_aliases` + تحديث `series_fts`.
  - عزل كل عنوان منخفض الثقة أو غامض في `unresolved.db`.
  - **Done:** اختبار محاكاة `429`، اختبار Fallback، واختبار عدم تلويث `istiraha.db` بالغامض.

- [ ] **Task 2.3 — مولّد التقارير والتحقق الصفري (`reporter.py`)**
  - القراءة بوضع **`file:...?mode=ro` فقط**.
  - تصدير الـ **`6 CSV`**: `summary_report.csv`, `missing_episodes.csv`, `duplicates_report.csv`, `web_needed.csv`, `naming_issues.csv`, `migration_plan_dry_run.csv`.
  - البث التدريجي لـ **`download_manager_report.md`** (دفعات `batch_01.md...` + `INDEX.md`) مع نطاقات مضغوطة (`S02E08–S02E12`) و`export_checkpoint.json` صغير (< 200B) بالكتابة الذرّية.
  - تطبيق **`Zero-Omission Check`** (يفشل بكود خروج غير صفري عند فرق صف واحد).
  - **Done:** نجاح `tests/test_zero_omission.py` على بيانات كاملة وعلى حالة محاكاة إسقاط صف متعمّد.

---

## المرحلة 3 — الفحص الصحي ومراقب الموارد والتخطيط (الباقة 2)
- [ ] **Task 3.1 — الفحص الصحي (`health_check.py`)**
  - قراءة تقرير خط أساس `S.M.A.R.T.` (`smartctl`) وحفظه في `disk_health_logs` (`GREEN/YELLOW/RED`).
  - فحص المستوى 2 بـ `ffprobe` (المدة، الترويسة، الدقة، الكودك) بخيط واحد `-threads 1` + فحص `-sseof -1` الاختياري.
  - حفظ النتيجة مع `(file_size_at, file_mtime_at)` حتى لا يُعاد فحص ملف لم يتغير.
  - **Done:** اختبار على ملفات سليمة + `0B` + مبتور (mock/sample).

- [ ] **Task 3.2 — مراقب الموارد (`watchdog.py`)**
  - مراقبة `CPU%`, `RAM%`, `Disk I/O`, `Network MB/s`, `Free Space`, وحجم `-wal` عبر `psutil` كل `2–5s`.
  - تطبيق السُلَّم المتدرّج: أخضر / أصفر (تهدئة) / برتقالي (`Auto-Pause`) / أحمر (إيقاف آمن).
  - **Done:** اختبار وحدة يحاكي تجاوز حدود `CPU/RAM/Free Space` ويؤكد الاستجابة الصحيحة.

- [ ] **Task 3.3 — مخطط التفرعات والتوزيع (`planner.py`)**
  - دعم `--source-root` من أي نقطة (مسلسل / قسم / قرص / الاستراحة كاملة).
  - استعراض التفرعات الكبيرة وأحجامها (مع طيّ المجلدات الوسيطة مثل `Server F`) وتعيين كل تفرّع يدوياً أو آلياً (`Bin-Packing` بالمسلسل كوحدة ذرّية) على أي قرص مع هامش أمان `50 GB`.
  - توليد `migration_plan` بـ `old_path` + `proposed_path` + `approved='NO'` + تصدير `migration_plan_dry_run.csv`.
  - **Done:** اختبار توزيع قسم `6.88 TB` (`Server F`) على قرصين وهميين (`مستمر + جديد` و`مكتمل + مدبلج`) مع منع تجاوز المساحة.

---

## المرحلة 4 — التنفيذ الآمن والاختصارات المتبادلة (اكتمال الباقة 2)
- [ ] **Task 4.1 — الاختصارات المتبادلة (`shortcuts.py`)**
  - إنشاء/تحديث اختصارات **`.lnk` بصيغة `UNC` (`\\Server\Share\...`)** وربطها في جدول `cross_links`.
  - **Done:** اختبار على Windows (`Kilo Code`) يتحقق من فتح الاختصار عبر مسار الشبكة لا حرف القرص.

- [ ] **Task 4.1b — الفحص المسبق (`app/preflight.py`)**
  - فحص الصلاحيات، المساحات والـ `Quota` (بدون مضاعفة هامش الأمان)، `SMART` باستخدام `expected_volume_serial`، والتصادمات (مع استثناء `RENAME_IN_PLACE` لحالة الأحرف).
  - تصنيف الأخطاء صراحةً دون مطابقة نصوص عربية، وتسجيلها دفعة واحدة عبر `error_tracker`.
  - **Done:** نجاح `tests/test_preflight_and_errors.py` شاملاً الحالات الحدية الثلاث.

- [ ] **Task 4.2 — محرك النقل الآمن (`executor.py`) + التحقق البعدي (`--verify`)**
  - تنفيذ الصفوف ذات `approved='YES'` فقط.
  - نفس القرص: `os.replace` مع `\\?\` و`Collision Check`.
  - بين قرصين: غلاف `Robocopy` (`/MT:1 /R:2 /W:3 /IPG`) + تحقق حجم/بصمة + نقل الأصل إلى `_QUARANTINE_DUPLICATES`.
  - `PAUSE.flag`، `--stop-at HH:MM`، `DEFERRED_LOCKED`، `Circuit Breaker`، `path_history`، `rollback_log`، وأمر `--rollback-batch <id>`.
  - **Done:** **اختبار `Chaos Test` كامل على مجلد وهمي في Windows** (إيقاف منتصف النقل + استئناف + تحقق `--verify` + تراجع كامل `--rollback-batch`) + مراجعة بشرية كاملة للملف.

---

## المرحلة 5 — واجهة التحكم المحلية والحزمة المحمولة (الباقة 3)
- [ ] **Task 5.1 — خادم `FastAPI` محلي على `127.0.0.1` + واجهة RTL داكنة (`app/web/`)**
  - تبويبات: العملاء | اللقطات | المزوّدون (`JSON` + اختبار اتصال) | الأداء والمراقب | النواقص والتالف | توزيع التفرعات والموافقة | التنفيذ الحي | بحث الزبائن `FTS5`.
  - **صفر روابط إنترنت/CDN** (خطوط وأيقونات محلية).
- [ ] **Task 5.2 — التجميع الأوفلاين وحماية النسخة**
  - تجميع مجلد `Istiraha_Suite_Portable/` (`wheels/`, `bin/`).
  - (اختياري) تجميع النسخة القابلة للتوزيع عبر `Nuitka` مع ربط ترخيص الجهاز.
