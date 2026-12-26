# PHASE_2_HEALTH_PLANNER_EXECUTOR.md — المخطط التنفيذي التفصيلي للمرحلة 2 (الباقة 2: الفحص والتخطيط والتنفيذ الآمن)
> **شرط الدخول:** اكتمال المرحلة 1 واجتياز كل اختبارات `pytest` و`test_safety_no_delete.py` و`Zero-Omission Check` بنجاح.
> **ملاحظة أجهزة الـ 14 سنة:** يُشغَّل كل ما يمس القرص بوضع **`legacy_server`** افتراضياً (`threads=1`, `BelowNormal/Idle`, `Circuit Breaker=3`).

---

## الجلسة 2.1 — الفحص الصحي التدريجي (`app/health_check.py`)
**الملفات المطلوبة:**
1. `app/health_check.py`
2. `tests/test_health_check.py`

**المتطلبات الدقيقة:**
- **خط أساس `S.M.A.R.T.` قبل لمس أي ملف (`collect_smart_baseline`):**
  - يستدعي `bin/smartctl.exe -j -H -A <device>` (`shell=False`) ويحفظ في `disk_health_logs`:
    `disk_model`, `disk_serial`, `power_on_hours`, `temperature_c`, `reallocated_sectors`, `pending_sectors`, `smart_status` (`GREEN` / `YELLOW` / `RED`).
  - أي قرص مصنّف **`YELLOW` أو `RED`** يُمنع التخطيط لنقله الثقيل تلقائياً إلا بإشارة موافقة صريحة (`allow_degraded_disk=True`).
- **فحص الفيديو العملي (`probe_video_file`):**
  - يُشغّل `bin/ffprobe.exe -v error -select_streams v:0 -show_entries stream=codec_name,width,height,bit_rate:format=duration,bit_rate -of json <path>` بخيط واحد (`-threads 1`).
  - يلتقط: `CORRUPT_UNREADABLE` (مثل `moov atom not found`)، `duration=0`، والدقة والكودك.
  - **فحص `-sseof -1` الاختياري (`check_eof=True`):** يشغّل `ffmpeg -v warning -sseof -1 -threads 1 -i <path> -f null -` لاكتشاف الحلقات المبتورة في نهايتها بسرعة.
  - **لا يُشغَّل الفكّ العميق** (`ffmpeg -v warning -xerror -f null -`) على الأرشيف القديم؛ يُتاح فقط كخيار `--deep` لملف مفرد يشكو منه الزبون أو لملفات `Server W` الجديدة.
  - **ذاكرة مؤقتة ذكية:** لا يُعاد فحص أي ملف إذا تطابق `(size_bytes, mtime_unix)` مع المسجّل في `health_checks`.

---

## الجلسة 2.2 — مراقب موارد السيرفر (`app/watchdog.py`)
**الملفات المطلوبة:**
1. `app/watchdog.py`
2. `tests/test_watchdog.py`

**المتطلبات الدقيقة (باستخدام `psutil`):**
- كل `2–5` ثوانٍ يُرجع قاموس قرار: `{"decision": "OK"|"THROTTLE"|"PAUSE"|"STOP", "cpu": ..., "ram": ..., "disk_mb_s": ..., "net_mb_s": ..., "free_gb": ..., "wal_mb": ..., "reason": ...}`.
- **الحدود القابلة للتعديل من `config.py` (الوضع الهادئ الافتراضي):**
  - `CPU > 75%` لمدة `10s` متواصلة ← **`THROTTLE`** (خفض الأولوية إلى `Idle` ومضاعفة `cooldown_ms`).
  - `RAM > 80%` أو `Net MB/s > max_net_mb_s` ← **`PAUSE`** (توقف مؤقت + `gc.collect()` + استئناف بعد استقرار `30s`).
  - `free_gb < safety_margin_gb (50 GB)` أو `consecutive_io_errors >= 3` ← **`STOP`** (إيقاف نهائي آمن وحفظ `WAL`).
  - حجم `-wal > 64 MB` ← استدعاء `wal_checkpoint(TRUNCATE)`.

---

## الجلسة 2.3 — مخطّط الجذر المرن والتفرعات وتوزيع الهاردات (`app/planner.py`)
**الملفات المطلوبة:**
1. `app/planner.py`
2. `tests/test_planner_branches.py`

**المتطلبات الدقيقة:**
- يقبل **`--source-root`** من أي مستوى: مسلسل / قسم / قرص / الاستراحة كاملة.
- **`discover_branches(conn, source_root)`:**
  - يطوي المجلدات الوسيطة الوحيدة تلقائياً (مثل `Server F`: `مسلسلات انمي L ← مكتبة المسلسلات الانــمــــــي`).
  - يعيد قائمة التفرعات الفعلية **والمنطقية** (من `istiraha.db` بعد المطابقة: مثال `مستمر + جديد` / `مكتمل + مدبلج`) مع حجم كل تفرّع، عدد الملفات، وعدد المجلدات.
- **التعيين المرن للأقراص:**
  - يقبل تعييناً يدوياً (`{"anime_ongoing": "\\\\Server01\\F", "anime_completed_dubbed": "\\\\Server01\\K"}`) مع عدّاد مساحة حي: `usable = free_bytes - safety_margin_bytes (50 GB)`.
  - يقبل توزيعاً آلياً (`First-Fit Decreasing` — Bin-Packing) على عدة أقراص بحيث يبقى **المسلسل الكامل أو سلسلة الأفلام الكاملة وحدة ذرّية واحدة لا تُقسَّم** (إلا بخيار صريح `--allow-season-split`).
- يكتب كل حركة مقترحة داخل `migration_plan` بقيمة **`approved = 'NO'`** ويحفظ **`old_path`** دائماً، ويصدّر `migration_plan_dry_run.csv` (مع عمود `approved` يغيّره المالك/المهندس إلى `YES`).
- يخطّط أيضاً لصفوف **`cross_links`** عندما ينقسم قسم واحد على قرصين أو أكثر.

**معيار القبول:** اختبار فعلي على بيانات **`Server F` (`6.88 TB`: أنمي `5,660.1 GB` + مدبلج `965.3 GB` + كارتون `422.8 GB`)** يرفض التعيين إذا تجاوز المساحة الحرة، ويقبل التوزيع الصحيح مع توليد صفوف `cross_links` المتبادلة.

---

## الجلسة 2.4 — الاختصارات المتبادلة الآمنة (`app/shortcuts.py`)
**الملفات المطلوبة:**
1. `app/shortcuts.py`
2. `tests/test_shortcuts.py`

**المتطلبات الدقيقة:**
- على **Windows**: يستخدم `pywin32` (`win32com.client` / `WScript.Shell`) لإنشاء اختصارات **`.lnk`** تشير حصراً إلى **مسار شبكة `UNC` (`\\Server\Share\...`)** — ويرفض أي مسار يبدأ بحرف قرص محلي مثل `F:\`!
- على **Linux (للاختبار فقط):** يولّد وصف/قالب الاختصار ويُختبر منطق `sync_cross_links` دون لمس `COM`.
- يمنع إنشاء أي `Junction` أو `Symlink` للمجلدات.
- مثال عملي:
  - القرص 1 (`مستمر + جديد`): **`تابع — أنمي مكتمل ومدبلج.lnk`** ← `\\Server01\K\Anime_Completed_Dubbed`.
  - القرص 2 (`مكتمل + مدبلج`): **`تابع — أنمي مستمر وجديد.lnk`** ← `\\Server01\F\Anime_Ongoing`.

---

## الجلسة 2.5 — محرك التنفيذ المقاوم للانقطاع + التحقق + التراجع (`app/executor.py`)
**الملفات المطلوبة:**
1. `app/executor.py`
2. `tests/test_executor_chaos.py` *(أهم اختبار في المشروع كله!)*

**المتطلبات الدقيقة:**
- **لا يقرأ إلا الصفوف التي تحقق:** `WHERE batch_id = ? AND approved = 'YES' AND exec_status = 'PENDING'`.
- **قبل كل عملية:** يفحص `PAUSE.flag`، `--stop-at HH:MM`، و`watchdog.check_resources(...)`.
- **تطبيق بادئة المسارات الطويلة (`\\?\` أو `\\?\UNC\`)** تلقائياً على Windows.
- **نفس القرص (`RENAME_IN_PLACE`):**
  1. `Collision Check` (إن وُجد الهدف ← `SKIP_CONFLICT`).
  2. `os.replace(src, dst)` الذرّي.
  3. تسجيل في `path_history` و`rollback_log`.
- **بين قرصين (`COPY_VERIFY_MOVE`):**
  1. استدعاء **`Robocopy`** (`shell=False`) إلى ملف/مجلد مؤقت بخيارات آمنة: `/MT:1 /R:2 /W:3 /IPG:<throttle_ms> /COPY:DAT`. *(ممنوع `/MIR` و`/PURGE` و`/MOV`!)*.
  2. التحقق من الحجم (وبصمة `blake3` للملفات الحساسة أو أول+وسط+آخر 1MB).
  3. إعادة التسمية للاسم النهائي وتحديث `exec_status='DONE'` في SQLite (`COMMIT` لكل ملف!).
  4. نقل الأصل إلى `/_QUARANTINE_ORIGINALS/<batch_id>/` (صفر حذف!).
- **عند `PermissionError`:** علّم الصف `DEFERRED_LOCKED` وأكمل غيره (ثم أعد محاولته في نهاية الدفعة).
- **`verify_batch(conn, batch_id)` (`--verify`):** يثبت تطابق `(المتبقي بالمصدر + المنقول + المعزول بالحجر)` = الإجمالي قبل التشغيل، صفر بقايا مؤقتة `.istiraha_part`، وسلامة `rollback_log`.
- **`rollback_batch(conn, batch_id)`:** يعكس كل حركات الدفعة بالترتيب العكسي باستخدام `rollback_log`.

**معيار القبول الإلزامي (Chaos Test على مجلد وهمي):**
- محاكاة مجلد بـ 50 ملفاً (عربي، تطويل، رموز اتجاه، مسار طويل، `0B`، ملف مقفول، وتصادم اسم).
- قطع التنفيذ في المنتصف (`PAUSE.flag` / استثناء مفاجئ) ← إعادة التشغيل ← استئناف كامل ← `--verify` ينجح 100% ← `--rollback-batch` يعيد كل ملف لمساره الأصلي بالبايت!
- **مراجعة بشرية كاملة لملف `executor.py` قبل تشغيله لأول مرة على أي سيرفر حقيقي.**


## تحديثات التحصين (v3.2.0)
- **حاسم في `executor.py`:** أكواد خروج `Robocopy` **`0..7` تعني نجاحاً**، و**`>= 8` تعني فشلاً** (ممنوع `check=True`!).
- **نقل الملفات المرافقة إلزامياً (`companion_group_id`):** أي `.srt/.ass/.nfo`/بوستر يُنقل مع حلقته.
- **مقارنة المسارات بلا حساسية لحالة الأحرف (`normalize_win_compare_path`)** لمنع تصادم `Show.mp4` مع `show.mp4` على NTFS.
- **تمييز `SMB Drop` عن أخطاء الهارد الفيزيائي** داخل `Circuit Breaker`.
- اختبارات إضافية إلزامية: `tests/test_robocopy_exit_codes.py` و`tests/test_companion_subtitles.py`.
