# PHASE_3_WEB_UI_AND_PORTABLE.md — المخطط التنفيذي التفصيلي للمرحلة 3 (الباقة 3: الواجهة الشاملة + الحزمة المحمولة)
> **شرط الدخول:** نجاح المرحلتين 1 و2 واجتياز كل الاختبارات (`pytest`, `test_safety_no_delete`, `test_no_stubs`, `test_zero_omission`, `Chaos Test`).
> **القيود:** **صفر روابط إنترنت / CDN** في الواجهة (الخطوط والأيقونات محلية 100%)، وتعمل على **`127.0.0.1` فقط** افتراضياً.

---

## الجلسة 3.1 — واجهة الأوامر الموحّدة (`app/cli.py`)
ربط كل الموديولات بأوامر واضحة وسهلة الاستخدام مع شاشات `rich` (دون أي منطق أعمال داخل `cli.py`):
- `istiraha client create|list|backup`
- `istiraha scan import-zip <path> --client <slug>`
- `istiraha match run --client <slug> [--section anime]`
- `istiraha report export --client <slug> [--batch-size 100]`
- `istiraha health smart|probe --client <slug> [--check-eof]`
- `istiraha plan branches|build --client <slug> --source-root <path>`
- `istiraha exec run --client <slug> --batch-id <id> [--stop-at 23:30]`
- `istiraha exec verify|rollback --client <slug> --batch-id <id>`
- `istiraha links sync --client <slug>`
- `istiraha ui --host 127.0.0.1 --port 8765`

---

## الجلسة 3.2 — خادم الواجهة المحلية (`app/web/server.py`)
خادم `FastAPI` محلي خفيف يقرأ/يكتب الإعدادات في `settings` ويدير العملاء والمهام في الخلفية بأمان:
- **إدارة العملاء:** `/api/clients` (`GET`, `POST`, `backup`).
- **المزوّدون الخارجيون:** `/api/providers` (قراءة/تعديل/استيراد/تصدير `providers/*.json` + `/api/providers/{id}/test` لاختبار الاتصال والزمن وعرض عيّنة الرد).
- **إعدادات الأداء والمراقب:** `/api/settings/{scope}` (`legacy_server`/`balanced`/`fast` + كل الحدود الرقمية).
- **الاستعراض والتقارير:** `/api/summary`, `/api/missing`, `/api/duplicates`, `/api/naming-issues`, `/api/unresolved`, `/api/health`.
- **توزيع التفرعات والاختصارات:** `/api/planner/branches`, `/api/planner/build`, `/api/planner/approve` (موافقة انتقائية بالمسلسل/القسم/القرص).
- **التنفيذ الحي والمراقب:** `POST /api/exec/start`, `POST /api/exec/pause` (ينشئ `PAUSE.flag`!), `GET /api/exec/stream` (Server-Sent Events يعرض `CPU% | RAM% | Disk MB/s | Net MB/s | حالة Watchdog | المنجز/الإجمالي`).
- **بحث الزبائن الفوري (`FTS5`):** `/api/search?q=...` (يدعم الوضع القراءة فقط على الشبكة المحلية عند فتح صفحة الكتالوج منفصلة!).

---

## الجلسة 3.3 — الواجهة الأمامية RTL الداكنة (`app/web/static/`)
ملفات: `index.html`, `styles.css`, `app.js` + خطوط عربية محلية (`Cairo`/`Tajawal` `.woff2`) + أيقونات SVG محلية (**صفر CDN**):
- **الشريط الجانبي:** مبدّل العملاء (`+ زبون جديد`) + حالة اللقطة الحالية + مؤشر `Watchdog` الحي (أخضر/أصفر/برتقالي/أحمر).
- **تبويب 1 — لوحة التحكم والملخص:** حجم المكتبة، عدد الفيديوهات، النواقص، التالف (`0B` والمشتبه فيه)، المكررات، وآخر فحص `S.M.A.R.T.`.
- **تبويب 2 — اللقطات والاستيعاب:** رفع/اختيار `Snap2HTML` أو `.zip` + شريط تقدم حقيقي.
- **تبويب 3 — المزوّدون والمطابقة:** تحديد (`Search` / `Lists` / `Fallback`) لكل قسم + تحرير ملف `JSON` للمزوّد مباشرة + مفاتيح API مخفية + حد الثقة + زر **`اختبار الاتصال`**.
- **تبويب 4 — إعدادات الأداء والمراقب:** أزرار `السيرفر القديم` / `المتوازن` / `السريع` + أشرطة تعديل لكل حد (`Threads`, `CPU Priority`, `Cooldown`, `IPG`, `RAM%`, `CPU%`, `Net MB/s`, `Free Margin GB`, `Circuit Breaker`, `Stop-At`).
- **تبويب 5 — التقارير والنواقص والتالف:** جداول فرز وبحث + أزرار توليد وتنزيل الـ **`6 CSV`** و**`download_manager_report.md` (`INDEX.md`)** مع إظهار نتيجة **`Zero-Omission Check`**.
- **تبويب 6 — توزيع التفرعات والموافقة:** اختيار `--source-root` ← عرض التفرعات وأحجامها ← تعيين القرص لكل تفرّع (مثل `مستمر + جديد` ← القرص 1، `مكتمل + مدبلج` ← القرص 2) ← شريط مساحة حي ← معاينة الاختصارات المتبادلة `UNC .lnk` ← مربعات اختيار الموافقة (`approved = YES/NO`).
- **تبويب 7 — التنفيذ الحي والتراجع:** أزرار `بدء` / `إيقاف لطيف (PAUSE)` / `تحقق بعدي` / `تراجع عن الدفعة` + سجل `rollback_log`.
- **تبويب 8 — واجهة بحث الزبائن (`FTS5`):** بحث فوري عربي/إنجليزي بالأسماء البديلة يعرض حالة المسلسل (*مكتمل / ناقص حلقة 4 / على `Server01`*).

---

## الجلسة 3.4 — التجميع المحمول أوفلاين وحماية النسخة (`Istiraha_Suite_Portable/`)
1. **تحميل المكتبات مسبقاً (`wheels/`):**
   ```bash
   pip download -r requirements.txt -d wheels/
   ```
2. **تجميع الأدوات الثنائية في `bin/`:**
   `ffmpeg.exe`, `ffprobe.exe`, `smartctl.exe` (نسخ Windows ثابتة وموثّقة البصمة `SHA-256`).
3. **سكريبت التشغيل بنقرة واحدة (`start_istiraha.bat`):**
   يفعّل البيئة المحمولة، يثبّت من `wheels/` أوفلاين عند أول تشغيل (`--no-index --find-links=wheels/`), ويشغّل `istiraha ui`.
4. **حماية الملكية الفكرية (عند الحاجة للتسليم على جهاز العميل):**
   - الخيار الأقوى: احتفظ بالبرنامج على لابتوبك فقط ووجّه نتائجه للعميل.
   - الخيار البديل: تجميع الكود عبر **`Nuitka`** إلى ملف تنفيذي أصلي `EXE` (بدل `PyInstaller` وحده) مع التحقق من معرّف الجهاز (`Hardware ID`) وتاريخ الصلاحية الشهري.
   - **قاعدة الشفافية:** أبقِ مخرجات خطة `Robocopy` أو وحدة النقل البسيطة قابلة للفحص من أي مهندس مستقل يختاره العميل.

## تحديثات التحصين (v3.2.0)
- **أمان `FastAPI`:** لوحة الإدارة على `127.0.0.1` فقط + رمز جلسة عشوائي **`X-Istiraha-Token`** + فحص `Host` + منع wildcard CORS.
- **فصل كتالوج البحث للزبائن (`QR`):** يعمل في تطبيق/راوتر منفصل بوضع **قراءة فقط (`?mode=ro`)** دون أي مسار API للكتابة.
- **سياسة تدوير النسخ الاحتياطية:** الاحتفاظ تلقائياً بآخر `5` نسخ احتياطية داخل `clients/<slug>/backups/` لمنع امتلاء القرص.
