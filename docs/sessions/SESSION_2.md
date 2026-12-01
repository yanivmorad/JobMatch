> **היסטורי (2026-12-01):** מבנה הסשנים הוחלף בסוכני-משנה בניהול המתאם. ראה `CLAUDE.md`, `.claude/agents/` ו-`docs/sessions/MAIN.md`.

# סשן 2: ארגון העבודה ב-JobMatch

אתה עובד בפרויקט JobMatch (`C:\Users\yc\JobMatch`, Windows) עם גישה מלאה לקוד. אין לך זיכרון משיחות קודמות. כל מה שצריך נמצא כאן ובקבצים שאליהם הקובץ מפנה. **אל תסמוך על הממצאים בעיוורון.** הם נאספו ב-2026-11-25 בענף `redesign`. לפני שאתה בונה על ממצא, אמת אותו.

## 1. הקשר

**מה זה:** המשתמש מדביק הודעות גולמיות מקבוצות משרות (וואטסאפ) או קישורים. השרת מחלץ את קישורי המשרות, וצינור של שלושה workers מעבד אותם: פענוח (HireMeTech), אחר כך סריקה (ATS API, Jina, HTML, Playwright), ואחר כך ניתוח Gemini מול קורות החיים. התוצאה היא ציון, המלצה וחוסמים, ובנוסף יש מעקב הגשות וארכיון. FastAPI ו-Postgres (הטבלה `jobs` משמשת כתור עם `SKIP LOCKED`), ודשבורד React/Vite ב-`dashboard/`. תיאור מלא נמצא ב-`README.md`. צינור הסטטוסים מתועד בראש `src/workers/worker_manager.py`, והסכמה ב-`src/db/postgres.py`.

**ענפים (אומת ב-git):**
- `main`: כולל את PR #1 (`stabilize/cloud-ready`, תוכנית הייצוב) ואת PR #2 (כותרת משרה מתוך ההודעה). `stabilize/cloud-ready` ו-`origin/claude/jobmach-setup-search-cppbmi` מוזגו במלואם.
- `redesign` (נדחף ל-`origin/redesign`): 16 קומיטים לפני `main`, ולא מוזג. מתוכם 13 של העיצוב מחדש, ו-3 של `fix/intake-title-closed-job-queue-view` (Workday 403 נחשב משרה שהוסרה, ניקוי אימוג'י מכותרת, ניטור חי). **שלושת התיקונים בצד השרת (`src/scraper_service/site_apis.py`, `src/services/link_extractor.py`) עדיין לא נמצאים ב-`main`.** לא בדקתי אם יש PR, כי `gh` לא מותקן.
- `git status`: נקי. יש רק `.claude/` שלא במעקב (בתוכו `launch.json` בלבד). אין שינויים שלא נשמרו ואין רעש של סופי שורות (`core.autocrlf=true`).

**הרצות (אומת):**
- `pytest`: **294 עברו, 59 דולגו, 0 נכשלו.** כל 59 הדילוגים הם "TEST_DATABASE_URL not set": כל בדיקות ה-DB (צינור, retry, תפיסה כפולה, API, פרופיל, ארכוב) **לא הורצו**. אין DB לבדיקות כי Docker כבוי. **אזהרה:** הנתונים האמיתיים נמצאים ב-Postgres מקומי על פורט 1212, כפי שמוגדר ב-`.env`. אסור להריץ עליו בדיקות. `tests/conftest.py` מוחק את הסכמה ומסרב רק ל-DB ששמו לא מכיל "test".
- `npm run lint`: נקי. `npm run build`: עובר.

**מסמך מרכזי:** אין `CLAUDE.md` ואין `AGENTS.md`, לא בפרויקט ולא ברמת המשתמש. אין `.claude/agents` או `.claude/skills`, ואין CI (`.github/`). המסמך היחיד שכל סשן טוען הוא הזיכרון האוטומטי `~/.claude/projects/C--Users-yc-JobMatch/memory/MEMORY.md`. יש בו פרטים חשובים על הסביבה המקומית ועל השירותים החיצוניים, ופרט אחד ישן: לפיו `redesign` "לא נדחף", אבל בפועל הוא נדחף.

### ממצאים

| # | ממצא | נתיב | אומת/הוסק |
|---|---|---|---|
| F1 | ה-API פתוח ברשת המקומית: השרת מאזין על `0.0.0.0`, וב-`.env` אין `API_TOKEN`. מי שנמצא באותה רשת יכול לקרוא את קורות החיים (`/api/profile/resume`) | `run_server.bat`, `src/server.py` (`__main__`), `src/services/auth.py` | אומת בקריאה (בדקתי רק שמות משתנים ב-`.env`) |
| F2 | פעולות על משרה שלא קיימת מחזירות 200: retry (שמחזיר `status: null`), action, application-status, manual-update, manual-content ו-delete. לא נבדק אם השורה עודכנה | `src/routes/jobs_routes.py`, `src/db/jobs_repository.py` | הוסק מקריאה |
| F3 | `ActionRequest.action` הוא מחרוזת חופשית. כל ערך שאינו `none` מעביר את המשרה לארכיון | `src/models/job_models.py`, `update_user_action` | הוסק |
| F4 | פער בחוזה: הדשבורד שולח `url` ב-`POST /jobs/text`, אבל `TextSubmission` לא מכיל שדה כזה, ולכן הוא נזרק בשקט. `company` לא נשלח בכלל | `dashboard/src/services/taskService.js` (`addManualJob`), `src/models/job_models.py` | אומת בקריאה |
| F5 | כל שאר הקריאות מהדשבורד תואמות לנתיבים (method, נתיב ושדות). כל 13 הסטטוסים של `JOB_STATUSES` מופיעים ב-`jobStatus.js`, ויש בדיקה שאוכפת את זה | `dashboard/src/constants/jobStatus.js`, `tests/test_dashboard_statuses.py` | אומת (קריאה ובדיקה שעברה) |
| F6 | `DELETE /api/history` מוחק את כל הארכיון, כולל "דחייה" ו"ללא מענה". הניסוח בממשק תוקן, אבל השרת לא שונה. נדרשת החלטה | `clear_archived_jobs`, `docs/design/README.md` | אומת בקריאה |
| F7 | שבעה נתיבים לא מתועדים בטבלת ה-API ב-README: `/jobs/url`, `DELETE /jobs`, `/jobs/action`, `/jobs/manual-update`, `/jobs/{id}/manual-content`, `/jobs/application-status`, `DELETE /history`. `dashboard/README.md` הוא עדיין תבנית Vite | `README.md` | אומת |
| F8 | ל-`.env.example` חסרים `DB_POOL_MAX` ו-`DASHBOARD_DIR`, שהקוד קורא | `src/db/postgres.py`, `src/server.py` | אומת (grep) |
| F9 | נתיבים בלי בדיקת HTTP: `DELETE /jobs`, `/jobs/action`, `DELETE /history`, `/jobs/manual-update`, `/jobs/{id}/manual-content`, `/jobs/retry`. ברמת ה-repository, retry נבדק. לפונקציות `update_manual_job`, `manual_update_job_content`, `clear_archived_jobs`, `requeue_job` ו-`get_job_by_id` (ישירות) אין בדיקה | `tests/` | אומת (grep) |
| F10 | קיימות בדיקות לתפיסה כפולה (10 workers במקביל), ל-`reset_stuck_jobs`, ל-backoff, ל-429 ול-503, ל-`is_content_valid` ולוולידציה של פלט ה-AI (Pydantic). אבל בדיקות ה-DB שביניהן לא רצו בסשן הזה | `tests/test_pipeline_reliability.py`, `tests/test_engine.py`, `tests/test_content_validation.py` | קיום אומת, הצלחה לא |
| F11 | אין CI | (חסר `.github/`) | אומת |
| F12 | כללי בסיס שנבדקו ותקינים: אין סודות בקבצים במעקב. השם האישי לא מופיע בקוד, אלא רק ב-`data/` וב-`logs/`, ושניהם ב-gitignore. כל מעבר סטטוס עובר דרך `jobs_repository`. התפיסה מהתור היא רק ב-`fetch_next_job` עם `SKIP LOCKED`. Playwright נסגר ב-`finally`. אין `sleep` קבוע בלולאות התור. אין `ml-/pl-/left/right` בדשבורד | שונים | אומת (grep וקריאה) |
| F13 | `asyncio.wait_for` סביב `to_thread` לא עוצר את ה-thread אחרי timeout, כך שסריקה או דפדפן ממשיכים לרוץ ברקע | `src/workers/worker_manager.py` | הוסק |
| F14 | `GET /api/results` מחזיר את כל המשרות עם התיאור המלא בכל רענון. זה מעמיס על ה-egress החינמי של Neon | `get_all_jobs` | הוסק |
| F15 | הסקריפט `scripts/test_analysis.py` קורא את הפרופיל מ-`data/`, ולא מה-DB שהוא המקור הקובע | `scripts/test_analysis.py` | אומת בקריאה |
| F16 | `taskService.js` כותב ל-console כל payload, כולל תוכן קורות החיים בשמירה | `dashboard/src/services/taskService.js` | אומת |
| F17 | `/health` פתוח בלי טוקן ומחזיר פירוט שגיאות DB ואת תוקף הטוקן של HireMeTech. ה-docstring של `worker_manager` אומר "עד 60 שניות", אבל ברירת המחדל היא 3600 | `src/server.py`, `src/workers/worker_manager.py` | אומת |
| F18 | 135 משרות ישנות עם `job_title = "Unknown"` ב-DB האמיתי. ה-API לא מחזיר `updated_at` של הפרופיל | `docs/design/README.md` ("מה נשאר פתוח") | מתועד, לא אומת |
| F19 | ה-venv המקומי הוא Python 3.10 (EOL), וה-image הוא 3.12 | `requirements.txt`, `Dockerfile` | אומת |

### מצב התוכנית הקודמת: ייצוב והכנה לענן

הרשימה הממוספרת המקורית (17 סעיפים) לא שמורה בריפו. הבדיקות מפנות רק לסעיפים 2, 3, 5, 7, 8 ו-15. הטבלה ממופה לפי תוכן. **כל הסעיפים נמצאים ב-`main`.**

| סעיף | מצב | ראיה |
|---|---|---|
| `application_status` חסר ב-`CREATE TABLE` | בוצע | `init_db`, כולל migration ו-`tests/test_db_init.py` |
| `profile_routes` לא מחובר, נתיב לא תואם | בוצע | `server.py` מחבר ל-`/api/profile`, ויש `test_profile_routes.py` |
| `FAILED_RESOLVE` חסר בדשבורד | בוצע | `jobStatus.js`, `test_dashboard_statuses.py` |
| `auto_archive_old_applications` לא נקראת | בוצע | `maintenance_worker` (יומי), לפי `applied_at` |
| `return {...}, 400` | בוצע | `HTTPException`. ב-grep לא נשאר מקרה נוסף |
| `retry_job` שולח הכל לסריקה | בוצע | retry לפי השלב שנכשל, `test_jobs_api.py` |
| "יניב" בפרומפט | בוצע | `test_prompt_has_no_hardcoded_candidate_name` |
| קוד מת (`json_db.py`, `job_service.py`) | בוצע | הקבצים נמחקו |
| אין טסטים | בוצע | 353 בדיקות (59 דורשות DB) |
| תלויות חסרות בדשבורד, lint, נקודת כניסה, מפתח Gemini ב-URL, id ייחודי למשרה ידנית, סכמה idempotent | בוצע | הקומיטים `c18add3`, `3a5cab4`, `399dc1d`, `b92e5ef`, `658b74c`, `9a9b129` |
| docker-compose, `.env.example` | בוצע (חלקי: F8) | |
| סקריפטי בדיקה לסורק ולניתוח | בוצע | `scripts/` (חלקי: F15) |
| rate limiter, backoff ל-429/503, `retry_count` | בוצע | `src/workers/rate_limiter.py`, `fail_or_retry` |
| Dockerfile ל-512MB | בוצע | `INSTALL_PLAYWRIGHT=false`, `ENABLE_PLAYWRIGHT` |
| פרופיל ב-DB | בוצע | טבלת `profile` |
| טוקן API, `VITE_API_URL`, `/health`, `/ping` | בוצע | (F1: הטוקן לא מוגדר מקומית) |
| `render.yaml` עם DB חיצוני, README | בוצע | (F7) |
| **פריסה בפועל ל-Render ו-Neon** | **לא בוצע / לא ידוע** | אין ראיה בריפו. דורש חשבונות |

### מצב התוכנית הקודמת: עיצוב מחדש (ענף `redesign`)

| שלב | מצב |
|---|---|
| `docs/design/understanding.md` וצילומי "לפני" | בוצע |
| Design System (ארטיפקט, ו-`dashboard/src/styles/tokens.css`) | בוצע |
| כל המסכים (סקירה, לבדיקה, הגשות, קליטה, ארכיון, פרופיל), RTL, בהיר/כהה, נייד | בוצע. צילומי "אחרי" נמצאים ב-`docs/design/screens/after`. RTL אומת ב-grep |
| מיזוג ל-`main` | **לא בוצע** |
| נקודות פתוחות | ב-`docs/design/README.md`, בסעיף "מה נשאר פתוח" (F6, F18) |

## 2. מה המשתמש רוצה

- להבין איפה הפרויקט עומד באמת. הממצאים למעלה הם נקודת הפתיחה.
- חלוקה למשימות קונקרטיות לפי עדיפות, ומתוכה סוכני משנה ו-skills **שנגזרים מהעבודה בפועל**. סוכן ביקורת מקבל קריאה בלבד. skill נוצר רק לתהליך שחוזר בקוד.
- לעבוד בכמה סשנים במקביל עם תיאום אמין ביניהם. אתה מחליט כמה סשנים ואילו.
- כל דבר חדש נבנה על מה שקיים ולא משכפל אותו.

## 3. טיוטת משימות ותחומים (אפשר לתקן)

| מזהה | עדיפות | משימה | גודל | תלויות | קבצים | חסם |
|---|---|---|---|---|---|---|
| T1 | P0 | להריץ את 59 בדיקות ה-DB על DB בדיקות (compose, פורט 5434, `jobmatch_test`) ולתקן מה שנכשל | S | — | `tests/` | Docker כבוי, דרוש אישור להפעלה |
| T2 | P0 | ה-API לא פתוח ברשת: ברירת מחדל `127.0.0.1` מקומית, או אזהרה או סירוב כשאין טוקן ו-host אינו loopback (F1) | S | — | `run_server.bat`, `src/server.py`, `README.md` | אפשר עכשיו |
| T3 | P1 | למזג את `redesign` ל-`main` (PR), כולל 3 תיקוני השרת | M | T1 | — | החלטה של המשתמש |
| T4 | P1 | 404 על משרה שלא קיימת, ו-`Literal` ל-`action` (F2, F3), עם בדיקות HTTP לנתיבים החסרים (F9) | M | T1 | `src/routes/jobs_routes.py`, `src/db/jobs_repository.py`, `src/models/job_models.py`, `tests/test_jobs_api.py` | אפשר עכשיו |
| T5 | P1 | לסגור את פער החוזה במשרה ידנית (F4): להחליט אם השרת מקבל `url` ו-`company` או שהדשבורד מפסיק לשלוח | S | T3 | `job_models.py`, `jobs_routes.py`, `taskService.js`, `IntakeScreen.jsx` | אפשר עכשיו |
| T6 | P1 | CI: pytest עם שירות Postgres, ו-`npm ci`, lint ו-build | M | T1 | `.github/workflows/` (חדש) | דחיפה ל-GitHub |
| T7 | P1 | התאמת התיעוד: טבלת ה-API (F7), `.env.example` (F8), `dashboard/README.md` | S | T3, T4 | `README.md`, `.env.example`, `dashboard/README.md` | אפשר עכשיו |
| T8 | P1 | פריסה בפועל ל-Render ו-Neon, ובדיקת `/health` | M | T2, T3, T6 | `render.yaml` | חשבונות Render ו-Neon, מפתחות |
| T9 | P1 | החלטה על `DELETE /history` (F6), ותיקון ב-DB של 135 משרות עם כותרת "Unknown" (F18) | S | — | `jobs_repository.py` | החלטה. התיקון נוגע ב-DB האמיתי |
| T10 | P2 | `updated_at` לפרופיל ב-API ובדשבורד | S | T3 | `profile_routes.py`, `profile_service.py`, `ProfileScreen.jsx` | — |
| T11 | P2 | `test_analysis.py` יקרא את הפרופיל מה-DB (F15) | S | — | `scripts/test_analysis.py` | הרצה שלו צורכת מכסת Gemini |
| T12 | P2 | להסיר את הלוגים של payload ב-console (F16), ולצמצם את מה ש-`/health` חושף (F17) | S | — | `taskService.js`, `server.py` | — |
| T13 | P2 | `/results` קל יותר: בלי `full_description` ברשימה, או דפדוף (F14) | M | T3 | `jobs_repository.py`, `jobs_routes.py`, דשבורד | — |
| T14 | P2 | thread שממשיך לרוץ אחרי timeout (F13): לחקור, ולתקן רק אם זה באמת בעיה | M | — | `worker_manager.py`, `scraper_service/` | — |
| T15 | P2 | מעבר של ה-venv ל-Python 3.12 (F19) | S | — | `requirements*.txt` | pip install דורש אישור |
| T16 | עתידי | בוט טלגרם (webhook, סינון chat ID). ה-API כבר מוכן: `POST /api/jobs/raw` ו-`GET /api/jobs/{id}` | L | T8 | חדש: `src/routes/` או `src/bot/` | כתובת ציבורית וטוקן בוט |

**תחומים:**
- **DB ו-API:** `src/db/`, `src/routes/`, `src/models/`, `src/server.py`, `src/services/{intake,auth,profile_service,job_fields}.py`
- **צינור:** `src/workers/`, `src/scraper_service/`, `src/engine.py`, `src/services/{description,link_extractor}.py`, `scripts/`
- **דשבורד:** `dashboard/`
- **תשתית ותיעוד:** `Dockerfile`, `docker-compose.yml`, `render.yaml`, `.env.example`, `run_server.bat`, `requirements*.txt`, `README.md`, `.github/`

**נקודות שמחייבות תיאום:**
1. סטטוסים וסכמה: `src/db/postgres.py` (`JOB_STATUSES`, `init_db`), `dashboard/src/constants/jobStatus.js` ו-`tests/test_dashboard_statuses.py`.
2. חוזה ה-API: `src/models/job_models.py` ו-`src/routes/*` מול `dashboard/src/services/taskService.js`.
3. `src/services/link_extractor.py` משמש גם את ה-intake, גם את ה-resolver וגם את התצוגה המקדימה.
4. כל משתנה סביבה חדש מחייב עדכון של `.env.example`, `render.yaml` ו-README.

**סוכנים ו-skills מוצעים** (אין שום דבר כזה היום):
- **skill "שינוי סכמה או סטטוס לאורך השכבות":** ערך ב-`JOB_STATUSES` או `ALTER ... IF NOT EXISTS` ב-`init_db`, אחר כך פונקציה ב-`jobs_repository`, route, `jobStatus.js` או `taskService.js`, ולבסוף בדיקה. הדפוס חזר ב-`FAILED_RESOLVE`, `retry_count`/`not_before`, `source_url`, `applied_at` וטבלת `profile`.
- **skill "תמיכה באתר משרות חדש":** extractor ב-`site_apis.py`, סמנים ב-`validate_content`, בדיקות ב-`test_site_apis.py` ו-`test_content_validation.py`, והוספה לרשימת `scripts/test_scraper.py`. הדפוס חזר ב-Workday, BambooHR, HireMeTech, MazeBolt ו-Workday 403.
- **skill "הרצת בדיקות עם DB ב-Windows":** הפעלת Docker, compose project נפרד, `createdb jobmatch_test`, `TEST_DATABASE_URL` עם `127.0.0.1`, ולעולם לא פורט 1212. ההליך חוזר ונוטה לטעויות, והפרטים כבר נמצאים בזיכרון וב-README.
- **סוכן `code-reviewer` (קריאה בלבד):** בודק diff מול "כללים שאסור לשבור" (F12, ועוד: `HTTPException`, משתנה סביבה ב-`.env.example`, בדיקה לכל באג).
- **לא ליצור:** סוכן "מפתח" לכל תחום (זה תפקיד הסשנים). סוכן עיצוב (העיצוב גמור ויש Design System). סוכן פריסה (חד-פעמי וחסום). סוכן לכיול הפרומפט של Gemini (צורך מכסה, וההחלטה של המשתמש). skill "תיקון באג עם טסט" (זה כלל של שורה אחת ב-AGENTS.md, לא תהליך). סוכן לבוט (עוד לא התחיל).

## 4. מה לעשות בסשן הזה, לפי הסדר. **עצור לאישור בסוף כל שלב.**

1. **אימות ותיקון הטיוטה.** אמת בקצרה את הממצאים שהמשימות נשענות עליהם, ותקן את טבלת המשימות. אחר כך שאל עד 5 שאלות שרק המשתמש יכול לענות עליהן. מועמדות: מה עושים עם `redesign`, ומתי ממזגים. האם הפריסה ל-Render ו-Neon עדיין המטרה, והאם יש חשבונות. כמה מכסת Gemini וקרדיט Jina מותר לצרוך לבדיקות. מה `DELETE /history` אמור למחוק. האם מותר להפעיל Docker לבדיקות DB, והאם הרשימה המקורית של 17 הסעיפים עדיין קיימת אצלו.
2. **מסמך מרכזי.** אין כזה, ולכן הצע `AGENTS.md` בעברית: מפת תיקיות, פקודות (מתוך README), צינור הסטטוסים, "כללים שאסור לשבור" ואיך מוסיפים סטטוס, אתר או נתיב. הצע גם `CLAUDE.md` שמכיל רק `@AGENTS.md`. הפנה לקבצים במקום להעתיק אותם. הצג את הטיוטה לפני שאתה כותב.
3. **מבנה הסשנים.** החלט כמה סשנים לפתוח ואילו. לכל סשן כתוב שורה אחת: תחום, תיקיות בבעלותו, branch או worktree, ומשימות. הסבר גם מתי **לא** לפתוח עוד סשן: כשמשימות נוגעות באותם קבצים, כשמשימה תלויה ב-T1 או ב-T3, או כשמשימה תלויה ב-migration שעוד לא נכנס. שים לב ש-T3 משפיע על כל עבודת הדשבורד, ולכן כדאי לסגור אותו לפני שמפצלים.
4. **מנגנון תיאום.** הסשנים לא מדברים זה עם זה ישירות, ולכן הצע מנגנון שמבוסס על קבצים ועל git: לוח משותף (למשל `docs/BOARD.md` עם סטטוס ובעלים לכל משימה), קובצי מסירה (handoff), כלל "מי נוגע במה" (במיוחד בשלוש נקודות התיאום בסעיף 3), branch לכל סשן, וסדר מיזוג. **בדוק ב-https://code.claude.com/docs/en/** אם קיימת היום אפשרות מובנית לתיאום בין סשנים או סוכנים (למשל agent teams). הסבר אם היא מתאימה לפרויקט הזה ומה המגבלות שלה, ואל תניח.
5. **בניית הסוכנים וה-skills שאושרו**, תחת `.claude/agents/` ו-`.claude/skills/`. היום יש שם רק `launch.json`. אל תדרוס אותו.
6. **פרומפט פתיחה קצר לכל סשן**: תפקיד, תחום, משימות, איך לתאם, ומתי לעצור.

## 5. כללים

- תוכן הקבצים בעברית. התקשורת עם המשתמש בעברית. הוא עובד לפעמים מהטלפון, ולכן כל הודעת סיום צריכה לעמוד בפני עצמה.
- לא לדרוס קבצים קיימים: להציג מה ישתנה ולמזג.
- לא לעשות commit, push, מיזוג או מחיקה (כולל ענפים ישנים) בלי אישור.
- לא להריץ בלי אישור שום דבר שצורך מכסת Gemini או Jina: את ה-workers, את השרת מול DB אמיתי, `scripts/test_scraper.py` ו-`scripts/test_analysis.py`. גם לא `pip install`, `npm install`/`npm ci`, `playwright install` או `docker compose up`.
- לא לגעת ב-DB האמיתי (פורט 1212) ולא ב-volume `jobmatch_pgdata`.
- לא להמציא מגבלות של שירותים חיצוניים. לבדוק בתיעוד עדכני ולדווח.
