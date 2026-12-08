# לוח המשימות

> נערך רק על ידי המתאם (הסשן הראשי, `CLAUDE.md`), ונכנס ל-`main`. סוכן-משנה קורא אותו עם
> `git show origin/main:docs/BOARD.md` ומדווח בקובץ handoff (`docs/handoff/T<n>.md`, לפי `docs/handoff/TEMPLATE.md`).
> המחזור: ה-skill `orchestrate`. פרומפט הפתיחה של הסשן הראשי: `docs/sessions/MAIN.md`.
> סטטוסים: פתוח · בעבודה · ב-PR · מוזג · חסום

## סוכנים (`.claude/agents/`)
| סוכן | ענפים | DB בדיקות (127.0.0.1:5434) | בבעלותו |
|---|---|---|---|
| מתאם (הסשן הראשי) | `main`, `chore/<נושא>` | `jobmatch_test` | `docs/BOARD.md`, מיזוגים, ענפים |
| `api-dev` | `api/T<n>-<נושא>` | `jobmatch_test_t<n>` | `src/db/`, `src/routes/`, `src/models/`, `src/server.py`, `src/services/{intake,auth,profile_service,job_fields}.py`, `dashboard/src/services/taskService.js`, `dashboard/src/components/screens/{Intake,Profile}Screen.jsx` (ל-T5 ול-T10) |
| `pipeline-dev` | `pipeline/T<n>-<נושא>` | `jobmatch_test_t<n>` | `src/workers/`, `src/scraper_service/`, `src/engine.py`, `src/services/{description,link_extractor}.py`, `scripts/` |
| `dashboard-dev` | `dashboard/T<n>-<נושא>` | — | `dashboard/` חוץ מ-`taskService.js` |
| `infra-dev` | `infra/T<n>-<נושא>` | `jobmatch_test_t<n>` | `.github/`, `Dockerfile`, `docker-compose.yml`, `render.yaml`, `requirements*.txt`, `README.md`, `.env.example`, `dashboard/README.md` |
| `code-reviewer` | — | — | קריאה בלבד, אחרי כל משימה |
| `local-verifier` | `main` מקומי | `jobmatch_test`, `jobmatch_test_smoke` | לא עורך קוד |
| `deployer` | push ל-`main` בלבד | — | `.claude/deploy.local.json` (ב-gitignore) |

**חריגות מוסכמות:** `api-dev` מוסיף שורת קריאה ב-`src/workers/worker_manager.py` (`maintenance_worker`)
עבור T17. כל סוכן שמוסיף משתנה סביבה מוסיף שורה ב-`.env.example`, ב-`render.yaml` ובטבלה ב-README.
את המבנה של שלושת הקבצים קובע `infra-dev`. משימה שחוצה תחומים: רשימת קבצים מפורשת בפרומפט.
ההיסטוריה של מבנה הסשנים (S0/S-API/S-Pipeline/S-Infra): `docs/sessions/S-*.md`.

## משימות
| מזהה | P | משימה | בעלים | סטטוס | תלוי ב | ענף / PR |
|---|---|---|---|---|---|---|
| T1 | P0 | בדיקות DB (59) + תיקונים | S0 | הושלם 2026-11-25: 353 עברו, 0 דולגו, אין תיקונים | — | `redesign` |
| T3 | P1 | מיזוג `redesign` ל-`main` + מחיקת ענפים שמוזגו | S0 | מוזג 2026-11-25 (fast-forward). מחיקת ענפים: אושרה 2026-12-01, בסוף התוכנית | T1 | `redesign` |
| T0 | P1 | הגדרות: AGENTS/CLAUDE/.claude/BOARD | S0 | מוזג 2026-11-25 (ישירות ל-`main`, באישור) | T3 | `main` |
| T20 | P1 | מעבר למבנה סוכנים: `CLAUDE.md`, `.claude/agents/*`, `orchestrate`, הלוח | מתאם | מוזג 2026-12-01 | — | `main` |
| T2 | P0 | API לא חשוף ברשת (`HOST`, 127.0.0.1) + צמצום `/health` (T12b) | api-dev | מוזג 2026-12-02, נפרס (`9b56c45`). `/health` ציבורי: status, db.ok, workers.running; פירוט ב-`/api/health` | — | `api/T2-local-host-health` |
| T4 | P1 | 404 + `Literal` ל-action + בדיקות HTTP | api-dev | מוזג 2026-12-02, נפרס (`a12e0c5`). 404 ב-6 נתיבים, 422 על action/status לא מוכר, `DELETE /history` מחזיר `deleted` | T2 | `api/T4-404-literal` |
| T5 | P1 | חוזה משרה ידנית (`url`) + מחיקה גם לפי `source_url` | api-dev | מוזג 2026-12-02, נפרס (`7b85544`). `/jobs/text` מקבל `url` (409 כפילות, 422 לא תקין); `DELETE /jobs` לפי url OR source_url. אין עדיין שדה קישור ב-UI (שאלה למשתמש) | T4, T12a | `api/T5-manual-url` |
| T17 | P2 | מחיקה אוטומטית מהארכיון (`ARCHIVE_RETENTION_DAYS`=90) | api-dev | מוזג 2026-12-02, נפרס (`7172469`). כל משרה בארכיון (גם בשלב ראיון) נמחקת אחרי N ימים מהשינוי האחרון; תקרה 36500. בריצה הראשונה בענן: 0 נמחקו | T4, T14 | `api/T17-archive-retention` |
| T12a | P2 | לוגי console בדשבורד רק ב-DEV | api-dev | מוזג 2026-12-02, נפרס (`a12e0c5`). בייצור רק `API error: METHOD url -> status` | — | `api/T12a-console-dev-only` |
| T12b | P2 | צמצום `/health` (עם T2) · docstring 60/3600 (עם T14) | api-dev · pipeline-dev | מוזג 2026-12-02 עם T2 ו-T14 (`9b56c45`) | — | |
| T10 | P2 | `updated_at` לפרופיל | api-dev | מוזג 2026-12-02, נפרס (`7b85544`). migration additive; "עודכן לאחרונה" לכל שדה, נשמרים רק שדות שנערכו | T4 | `api/T10-profile-updated-at` |
| T13 | P2 | `/results` קל יותר (`GET /api/jobs/{id}` לתיאור) | api-dev | מוזג 2026-12-02, נפרס (`7172469`). `/results` קטן ב-93%; פרטים לפי id בדשבורד; 422 על id מחוץ ל-int32 ועל קישור לא תקין; `extract_job_links` שם קישור לא תקין ב-ignored | T5 | `api/T13-light-results` |
| T14 | P2 | thread שממשיך אחרי timeout | pipeline-dev | מוזג 2026-12-02 (`9b56c45`). F13 אומת: ה-thread ממשיך אבל לא כותב ל-DB, אין נזק. 6 בדיקות רגרסיה. ממצא משני: F23 | — | `pipeline/T14-thread-timeout` |
| T11 | P2 | `test_analysis.py` מה-DB | pipeline-dev | מוזג 2026-12-02 (`a12e0c5`). קורא את הפרופיל דרך `profile_service`; בלי פרופיל יוצא בלי Gemini | — | `pipeline/T11-T21-script-hermetic-tests` |
| T21 | P2 | בדיקות הרמטיות: בלי מפתחות ו-DB אמיתיים מ-`.env`, בלי רשת (F20, F21) | pipeline-dev | מוזג 2026-12-02 (`a12e0c5`). `DATABASE_URL` לא נגיש מחוץ ל-fixture `db`, פרופיל מבודד, פורט 1212 נדחה, שומר רשת | — | `pipeline/T11-T21-script-hermetic-tests` |
| T22 | P1 | הדשבורד מטפל ב-404 של T4: מחיקה = הצלחה, שאר הפעולות = רענון והודעה; rescan של קישור שפוענח לא מדווח הצלחה שקרית | dashboard-dev | מוזג 2026-12-02, נפרס (`a12e0c5`) | T4 | `dashboard/T22-handle-404` |
| T23 | P2 | `console.error(..., err)` בדשבורד מדפיס את אובייקט axios כולל גוף הבקשה: רק method/url/status | dashboard-dev | מוזג 2026-12-02 (`bf15257`). `describeError` ב-15 קריאות + סורק מבני ב-`tests/test_dashboard_error_logging.py` | T5 | `dashboard/T23-console-error-scrub` |
| T24 | P2 | `/docs`, `/redoc`, `/openapi.json` כבויים כש-`API_TOKEN` מוגדר (F24) + שגיאת פרופיל בלי טקסט DB (F25) | api-dev | מוזג 2026-12-02 | — | `api/T24-docs-profile-errors` |
| T26 | P2 | שדה "קישור למשרה" בטאב טקסט של משרה; 409/422 בלי לאבד את הטקסט (F26) | dashboard-dev | מוזג 2026-12-02 | T5 | `dashboard/T26-manual-link-field` |
| T27 | P1 | פיד נקי: משרות שסומנו "לא רלוונטי"/"הגשתי" לא בפיד; משרה בלי סימון 7 ימים עוברת לארכיון (`user_action='stale'`, maintenance) | api-dev + dashboard-dev | מוזג 2026-12-08 | — | `api/T27-stale-feed`, `dashboard/T28-job-page-feed` |
| T28 | P1 | דף משרה אחד מכל מסך (`#/job/<id>`, מסך מלא במובייל) | dashboard-dev | מוזג 2026-12-08 | — | `dashboard/T28-job-page-feed` |
| T29 | P1 | נוחות בטלפון: PWA (manifest, אייקונים), safe-area, מקלדת, הדבקה ארוכה, מטרות לחיצה 44px | dashboard-dev | מוזג 2026-12-08 | T28 | `dashboard/T29-mobile-pwa` |
| T30 | P1 | ניווט כמו באפליקציה: שם משרה = דף משרה; back: משרה ← מסך ← בית ← יציאה; hash לכל מסך | dashboard-dev | מוזג 2026-12-09 | T28 | `dashboard/T30-nav-back` |
| T31 | P1 | שיפורי עיצוב לפי סקר מובייל: החלטה בולטת בדף משרה, צ'יפ המלצה וחוסם בשורות, זמנים יחסיים, BiDi, ביטול אחרי החלטה (a); ארכיון עם סיבה, הגשות קומפקטיות, כשלונות מקופלים, שגיאת חיבור (b) | dashboard-dev | מוזג 2026-12-09 | T30 | `dashboard/T31a-job-page-rows`, `dashboard/T31b-screens` |
| T6 | P1 | CI (GitHub Actions, Python 3.12) | infra-dev | מוזג 2026-12-02 (squash, `8ff57d3`), ירוק על `9b56c45` | — | `infra/T6-ci` |
| T15 | P2 | Python 3.12 ב-venv | infra-dev | חלקי: CI בודק שאין לוגים ב-bundle, תיעוד 3.12, `.venv*/` ב-gitignore – מוזג ונפרס (`7b85544`). **חסום:** התקנת Python 3.12 מקומית מחכה לאישור UAC של המשתמש; ה-venv המקומי עדיין 3.10 | T6 | `infra/T15-python312` |
| T7 | P1 | התאמת תיעוד | infra-dev | מוזג 2026-12-02, נפרס (`7172469`). טבלת API מלאה, 37 משתני סביבה, `dashboard/README.md`, compose על 127.0.0.1 + `tests/test_compose.py` | T2, T4, T5 | `infra/T7-docs` |
| T8 | P0 | פריסה Render + Neon | S0 | עלה 2026-11-25: שירות `jobmatch` ב-Render (Free, Docker, Frankfurt; הכתובת בעמוד השירות, לא בריפו הציבורי). `/ping`, `/health` (DB 8ms, 4 workers), הדשבורד ו-401 בלי טוקן נבדקו | T3 | `main` (`a9ae914`) |
| T18 | P0 | בדיקת קצה לקצה: הודעת וואטסאפ אמיתית ← ציון בדשבורד. מקומית לפני הפריסה, ושוב על הענן | S0 | הושלם 2026-11-26 על הענן (בלי סיבוב מקומי): 4 משרות (HireMeTech עם טוקן, Comeet, Lever, Greenhouse) ← ציון תוך ~2 דקות, 2 קישורים שאינם משרות סוננו, 5 קריאות Gemini. 2 באגים בכותרת תוקנו (`a9b0a45`, `a8b7da1`) | T8 | `main` |
| T16 | P1 | בוט וואטסאפ (WhatsApp Cloud API): webhook, חתימה, רשימת מספרים מורשים, כפילויות, ציון חוזר לשולח | S0 | מוזג 2026-11-26. כבוי עד שמגדירים את Meta (`docs/whatsapp-setup.md`) | T8, T18 | `feat/whatsapp-bot` |
| T19 | P1 | בוט טלגרם: אותו צינור (`bot_intake`, `notifier`), webhook שנרשם לבד, `/id` להקמה | S0 | מוזג 2026-11-26. כבוי עד `TELEGRAM_BOT_TOKEN` (`docs/telegram-setup.md`) | T16 | `feat/telegram-bot` |

## ממצאים פתוחים (נאספו ב-2026-11-25, לאמת לפני תיקון)
| # | ממצא | איפה | משימה |
|---|---|---|---|
| F1 | השרת מאזין על `0.0.0.0` ובלי `API_TOKEN` מקומית: קורות החיים חשופים ברשת. כבר יש אזהרה ב-startup | `run_server.bat`, `src/server.py` (`__main__`), `src/services/auth.py` | T2 |
| F2 | retry, action, application-status, manual-update, manual-content ו-delete מחזירים 200 על משרה שלא קיימת | `src/routes/jobs_routes.py`, `src/db/jobs_repository.py` | T4 |
| F3 | `ActionRequest.action` מחרוזת חופשית: כל ערך שאינו `none` מעביר לארכיון | `src/models/job_models.py`, `update_user_action` | T4 |
| F4 | הדשבורד שולח `url` ב-`POST /jobs/text`, ו-`TextSubmission` זורק אותו בשקט | `taskService.js` (`addManualJob`), `useJobActions.js`, `job_models.py` | T5 |
| F7 | שבעה נתיבים חסרים בטבלת ה-API ב-README. `dashboard/README.md` הוא תבנית Vite | `README.md` | T7 |
| F8 | `DB_POOL_MAX`, `DASHBOARD_DIR` חסרים ב-`.env.example` | `src/db/postgres.py`, `src/server.py` | T7 |
| F9 | בלי בדיקת HTTP: `DELETE /jobs`, `/jobs/action`, `DELETE /history`, `/jobs/manual-update`, `/jobs/{id}/manual-content`, `/jobs/retry`. בלי בדיקה: `update_manual_job`, `manual_update_job_content`, `clear_archived_jobs`, `requeue_job`, `get_job_by_id` | `tests/` | T4 |
| F13 | `asyncio.wait_for` סביב `to_thread` לא עוצר את ה-thread אחרי timeout (הוסק) | `src/workers/worker_manager.py` | T14 |
| F14 | `/results` מחזיר תיאורים מלאים. מוקל חלקית: הדשבורד מושך רק כש-`version` משתנה | `get_all_jobs` | T13 |
| F15 | `scripts/test_analysis.py` קורא את הפרופיל מ-`data/` ולא מה-DB | `scripts/test_analysis.py` | T11 |
| F16 | interceptors ב-`taskService.js` כותבים ל-console כל בקשה ותשובה (כולל קורות חיים), גם ב-build ייצור | `dashboard/src/services/taskService.js` | T12a |
| F17 | `/health` פתוח ומחזיר פירוט שגיאות DB ותוקף טוקן HireMeTech. ה-docstring של `worker_manager` אומר 60 שניות, ברירת המחדל 3600 (`queue_signal.py`) | `src/server.py`, `src/workers/worker_manager.py` | T12b |
| F19 | ה-venv המקומי Python 3.10, ה-image 3.12 | `requirements*.txt`, `Dockerfile` | T15 |
| F20 | `tests/conftest.py` ו-`postgres.py` טוענים `.env` כלפי מעלה: מ-worktree נטענים המפתחות האמיתיים ו-`DATABASE_URL` של פורט 1212 | `tests/conftest.py` | T21 |
| F21 | `test_auth_and_cloud.py`, `test_scraper.py` פונים לרשת אמיתית (`_try_direct_html`) | `tests/` | T21 |
| F22 | `docker-compose.yml` מפרסם את `app` כ-`8000:8000` על כל הממשקים (כמו F1) | `docker-compose.yml` | T7 |
| F23 | ב-resolver של HireMeTech (Playwright) ה-timeouts הפנימיים (~108 שנ') ארוכים מ-`RESOLVE_TIMEOUT_SECONDS` (60): Chromium יתום רץ במקביל למשרה הבאה, ו-`requests.Session` משותף. רלוונטי רק כש-Playwright פעיל. שינוי התנהגות: ממתין להחלטה | `src/scraper_service/resolvers.py` | — |
| F24 | `/docs`, `/redoc`, `/openapi.json` פתוחים בלי טוקן גם בענן (חושפים את מבנה ה-API, לא נתונים). תיקון: `FastAPI(docs_url=None, ...)` או מאחורי טוקן. שינוי התנהגות: ממתין להחלטה | `src/server.py` | T24 (מוזג 2026-12-02) |
| F25 | `profile_routes.py` מחזיר `detail=str(e)` בשגיאה (טקסט שגיאת DB ללקוח). תיקון: detail קבוע + `logger` | `src/routes/profile_routes.py` | T24 (מוזג 2026-12-02) |
| F26 | אין שדה קישור בטאב "טקסט של משרה" – ה-API תומך ב-`url` (T5) אבל הדשבורד לא שולח. שינוי UX: ממתין להחלטה | `IntakeScreen.jsx` | T26 (מוזג 2026-12-02) |

## החלטות
- 2026-12-08 משרה בפיד שלא סומנה 7 ימים עוברת לארכיון אוטומטית (`stale`). פתיחה בלבד לא נחשבת "נגיעה". "לא רלוונטי"/"הגשתי" לא מופיעות ברשימות של משרות חדשות.
- 2026-12-01 מעבר מסשנים לסוכני-משנה בניהול המתאם (`CLAUDE.md`). תוכנית "סגירת הלוח": 4 גלים, פריסה בסוף כל גל,
  בלי קריאות אמיתיות. `/health` הציבורי מצומצם לסטטוס, DB ו-workers; הפירוט ב-`/api/health` עם טוקן. T15: Python 3.12
  מותקן מקומית ב-winget (אפשרות א).
- 2026-11-25 `DELETE /api/history` ממשיך למחוק את כל הארכיון (F6 נסגר). 135 הכותרות "Unknown" לא מתוקנות.
- 2026-11-25 מחיקה אוטומטית מהארכיון אחרי 90 יום (T17).
- 2026-11-25 תקציב לבדיקות אמיתיות: עד 10 קריאות Gemini להרצה, תמיד באישור. בדיקות אוטומטיות = mock בלבד.
- 2026-11-25 `redesign` ממוזג אחרי ש-T1 עובר.
- 2026-11-25 המטרה: הכל עובד מקצה לקצה עם הדשבורד הקיים, פרוס על הענן (T8 + T18), בלי תקלות קצה.
  אחר כך בוט טלגרם להזנת קישורים ביומיום (T16). וואטסאפ ירד מהתוכנית.
- 2026-11-26 וואטסאפ חוזר לתוכנית (בקשת המשתמש): בוט רשמי דרך WhatsApp Cloud API, לא whatsapp-web
  (לא רץ על Render החינמי ומפר את תנאי השימוש).
- 2026-11-26 גם בוט טלגרם (בקשת המשתמש: "יותר קל לעבוד איתו"). שני הבוטים חולקים את `bot_intake` ו-`notifier`.
  חלון ההתראה: וואטסאפ 24 שעות (חלון השירות של Meta), טלגרם 48.
- 2026-11-26 כותרת שנוחשה מההודעה היא רמז ל-AI: אחרי הניתוח מוצג שם המשרה שה-AI קרא בדף. ערך
  שהמשתמש הקליד (משרה ידנית או עריכה) לא נדרס.
- 2026-11-25 תיאום: קבצים ו-git הם מקור האמת. הודעות בין סשנים רק כהתראה. agent teams לא בשימוש
  (ניסיוני, בלי worktree ובלי resume ל-teammates).

## חסמים ושאלות פתוחות
- 2026-12-01 טוקן HireMeTech ב-Render פג ב-2026-12-02 22:07 UTC: המשתמש מחליף. שמות משתני הסביבה ב-Render
  לא נקראים דרך ה-MCP: לבדוק בעמוד השירות לפני הפעלת בוט.
- T8: Neon נוצר 2026-11-25: פרויקט `jobmatch` (`curly-thunder-42165976`), branch `production`, Frankfurt, Free.
  Render: ל-GitHub App של Render נוספה גישה ל-`JobMatch` (ול-`myWhatsAppBot` בלבד). Blueprint `jobmatch`,
  Docker רץ ב-Free. `HIRE_ME_TECH_TOKEN`, `RESUME_TEXT` ו-`PERSONAL_CONTEXT_TEXT`
  לא הוגדרו: הפרופיל נכנס דרך מסך הפרופיל. `API_TOKEN` נחשף בצילום מסך בשיחה: הוחלף על ידי המשתמש 2026-11-26 08:13.
  `render.yaml`: נוסף `region: frankfurt`, ליד Neon (ברירת המחדל הייתה Oregon).
  ה-workspace ב-Render מכיל גם את `home-visit-*` ואת RidePals: 750 השעות החינמיות משותפות להם.
- מגבלות Gemini המדויקות מופיעות רק ב-AI Studio, אחרי התחברות (המשתמש).

## יומן מיזוגים
| תאריך | ענף | PR | הערות |
|---|---|---|---|
| 2026-11-25 | `redesign` | — (fast-forward, באישור המשתמש) | `main` = `ca3c3fa`. כולל את התיקונים Workday 403 וניקוי הכותרת |
| 2026-11-26 | `feat/whatsapp-bot`, `feat/telegram-bot` | — (merge, באישור המשתמש "תעשה מרג להכל") | 418 בדיקות עברו. כבויים עד שמגדירים את המשתנים |
| 2026-12-02 | מצב חסכוני: `api/T24-docs-profile-errors`, `dashboard/T26-manual-link-field` (בלי ביקורת, sonnet) | — | `main` = `ebc5e44`. F23 נדחה (HireMeTech, לבקשת המשתמש) |
| 2026-12-02 | גל 5: `dashboard/T23-console-error-scrub` | — (מיזוג מקומי, באישור התוכנית) | `main` = `bf15257` |
| 2026-12-02 | גל 4: `api/T17-archive-retention`, `infra/T7-docs`, `api/T13-light-results` | — (מיזוג מקומי, באישור התוכנית) | `main` = `7172469`, נפרס. 604 בדיקות. `ARCHIVE_RETENTION_DAYS=90` הוגדר ב-Render דרך ה-Blueprint |
| 2026-12-02 | גל 3: `infra/T15-python312`, `api/T5-manual-url`, `api/T10-profile-updated-at` | — (מיזוג מקומי, באישור התוכנית) | `main` = `7b85544`, נפרס, CI ירוק. 546 בדיקות. migration additive על profile |
| 2026-12-02 | גל 2: `api/T12a-console-dev-only`, `api/T4-404-literal`, `dashboard/T22-handle-404`, `pipeline/T11-T21-script-hermetic-tests` | — (מיזוג מקומי, באישור התוכנית) | `main` = `a12e0c5`, נפרס, CI ירוק. 514 בדיקות |
| 2026-12-02 | גל 1: T20, `infra/T6-ci` (squash), `api/T2-local-host-health`, `pipeline/T14-thread-timeout` | — (מיזוג מקומי, באישור התוכנית) | `main` = `9b56c45`, נפרס ב-Render, CI ירוק. 453 בדיקות |
| 2026-11-26 | `fix/e2e-titles` | — (fast-forward, באישור המשתמש לתקן באגים ולהעלות) | `main` = `a8b7da1`, נפרס ב-Render |
