# ארכיון הלוח

> משימות וממצאים שהושלמו, הועברו מ-`docs/BOARD.md` ב-2026-12-12. הפרטים המלאים: `docs/handoff/T<n>.md` וההיסטוריה ב-git.

## משימות שהושלמו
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
| T7 | P1 | התאמת תיעוד | infra-dev | מוזג 2026-12-02, נפרס (`7172469`). טבלת API מלאה, 37 משתני סביבה, `dashboard/README.md`, compose על 127.0.0.1 + `tests/test_compose.py` | T2, T4, T5 | `infra/T7-docs` |
| T8 | P0 | פריסה Render + Neon | S0 | עלה 2026-11-25: שירות `jobmatch` ב-Render (Free, Docker, Frankfurt; הכתובת בעמוד השירות, לא בריפו הציבורי). `/ping`, `/health` (DB 8ms, 4 workers), הדשבורד ו-401 בלי טוקן נבדקו | T3 | `main` (`a9ae914`) |
| T18 | P0 | בדיקת קצה לקצה: הודעת וואטסאפ אמיתית ← ציון בדשבורד. מקומית לפני הפריסה, ושוב על הענן | S0 | הושלם 2026-11-26 על הענן (בלי סיבוב מקומי): 4 משרות (HireMeTech עם טוקן, Comeet, Lever, Greenhouse) ← ציון תוך ~2 דקות, 2 קישורים שאינם משרות סוננו, 5 קריאות Gemini. 2 באגים בכותרת תוקנו (`a9b0a45`, `a8b7da1`) | T8 | `main` |
| T16 | P1 | בוט וואטסאפ (WhatsApp Cloud API): webhook, חתימה, רשימת מספרים מורשים, כפילויות, ציון חוזר לשולח | S0 | מוזג 2026-11-26. כבוי עד שמגדירים את Meta (`docs/whatsapp-setup.md`) | T8, T18 | `feat/whatsapp-bot` |
| T19 | P1 | בוט טלגרם: אותו צינור (`bot_intake`, `notifier`), webhook שנרשם לבד, `/id` להקמה | S0 | מוזג 2026-11-26. כבוי עד `TELEGRAM_BOT_TOKEN` (`docs/telegram-setup.md`) | T16 | `feat/telegram-bot` |
| T58 | P1 | זיכרון הגשות: `application_events` (טריגר), סיכום תוצאות, הגשה לא נמחקת | api-dev | מוזג 2026-12-29, נפרס 2026-12-30 (`dd9e88b`) |  | `docs/handoff/T58.md` |
| T59 | P1 | מסך ההגשות כזיכרון קבוע, ציר זמן בדף המשרה, ארכיון רק למה שלא הוגש | dashboard-dev | מוזג 2026-12-29, נפרס 2026-12-30 (`dd9e88b`) | T58 | `docs/handoff/T59.md` |
| T60, T65 | P1 | קריאת לוחות גיוס (`job_boards.py`) ורשימת התחלה של 40 חברות | pipeline-dev | מוזג 2026-12-29, נפרס 2026-12-30 (`dd9e88b`) |  | `docs/handoff/T60.md`, `T65.md` |
| T61 | P1 | מנוע המשרות הנבחרות: מעקב, סריקה יומית, מיון, אישור לסוכן | api-dev | מוזג 2026-12-29, נפרס 2026-12-30 (`dd9e88b`). **revert רק לפי "חזרה לגרסה קודמת" ב-handoff** | T58, T60, T63 | `docs/handoff/T61.md` |
| T62 | P1 | מסך "נבחרות", הגדרות והפעלה ראשונה | dashboard-dev | מוזג 2026-12-29, נפרס 2026-12-30 (`dd9e88b`) | T61 | `docs/handoff/T62.md` |
| T63, T64 | P1 | כיווני תפקיד ומיון מועמדות; שכר, תנאים וצעד בקריירה בניתוח | pipeline-dev | מוזג 2026-12-29, נפרס 2026-12-30 (`dd9e88b`) |  | `docs/handoff/T63.md`, `T64.md` |

## מה נבנה (הנוסח המלא מהלוח, 2026-12-29)
- **מה עובד:** הדבקת הודעות וואטסאפ → חילוץ קישורים → סריקה → ניתוח Gemini → ציון, המלצה וחוסמים. דשבורד PWA לטלפון:
  דף משרה אחד מכל מסך, back כמו באפליקציה, פיד בלי משרות שטופלו, משרה בלי סימון 7 ימים → ארכיון, ארכיון נמחק אחרי 90 יום,
  ביטול אחרי "הגשתי"/"לא רלוונטי", "נסה שוב" ראשי למשרה שנכשלה (T33), סימון הגשה בלי עדכון 14+ יום (T34). לוגו תיק עם וי (T35), אנימציית יציאה ומשוב לחיצה (T36). חיבור Manus לעדכון סטטוס הגשות מהמייל (T37-T39, `docs/manus-setup.md`), ושליחת משרות מ-Manus: קישורים מהמשתמש או חיפוש יזום לפי קריטריונים (T43, `POST /agent/v1/jobs`, scope `jobs:write`, 20 לבקשה / 50 ליממה). ההסבר של Manus למה שלח משרה נשמר ב-`agent_reason` ולא מתאפס (T44). Manus רואה ציון, המלצה, סיכום ומצב של משרות (T45, `GET /agent/v1/jobs`, אותו scope), ומסמן "הוגש" אחרי שהמשתמש אמר ששלח (T46, `POST /agent/v1/jobs/{id}/applied`). הסוכן (המשתמש קורא לו גם Muse) מעביר כל משרה לכל סטטוס (T47, `POST /agent/v1/jobs/{id}/status`). ההוראות המלאות למשתמש: `data/manus-guide.html` (מקומי, לא בריפו). פיתוח דשבורד בלי שרת: `mock-api` + `dashboard-mock` ב-launch.json (B5). בוטים (וואטסאפ, טלגרם) מוכנים וכבויים עד שהמשתמש מגדיר אותם.

## ממצאים שנסגרו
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
| F24 | `/docs`, `/redoc`, `/openapi.json` פתוחים בלי טוקן גם בענן (חושפים את מבנה ה-API, לא נתונים). תיקון: `FastAPI(docs_url=None, ...)` או מאחורי טוקן. שינוי התנהגות: ממתין להחלטה | `src/server.py` | T24 (מוזג 2026-12-02) |
| F25 | `profile_routes.py` מחזיר `detail=str(e)` בשגיאה (טקסט שגיאת DB ללקוח). תיקון: detail קבוע + `logger` | `src/routes/profile_routes.py` | T24 (מוזג 2026-12-02) |
| F26 | אין שדה קישור בטאב "טקסט של משרה" – ה-API תומך ב-`url` (T5) אבל הדשבורד לא שולח. שינוי UX: ממתין להחלטה | `IntakeScreen.jsx` | T26 (מוזג 2026-12-02) |

## יומן מיזוגים
| תאריך | ענף | PR | הערות |
|---|---|---|---|
| 2026-12-29 | `claude/pensive-hawking-kdncln` | — | T58–T65 (`dd9e88b`), נפרס 2026-12-30: זיכרון הגשות, משרות נבחרות, ושכר / תנאים / שדרוג |
| 2026-12-29 | `pipeline/T57-missing-primary-fallback` | — | T57 (סוגר F32): כשהמודל הראשי הוסר (404) המעבר לגיבוי מיידי. קודם `acquire` השווה לזמן שנמדד אחריו והתעכב משנייה ועד יותר מ-25. ביקורת: אין ממצאים. pytest 1039/0 נכשלו, ובדיקת המודל שהוסר מסתיימת. מיזוג `70edd94` |
| 2026-12-29 | `claude/focused-cerf-8cxao2` | — | T54-T56: הסוכן מבין את התור ומקבל רק ציון סופי. T54: ציון, המלצה, סיכום, סיכוי וחוסמים ב-`/agent/v1` רק ב-`score_status: final` (קודם חזר ציון ישן בזמן ניתוח חוזר). T55: `GET /agent/v1/queue?ids=` עם `all_done` ו-`next_check_in_seconds`. T56: ההוראות: מחכים ל-`all_done`, דוח אחד. בלי סכמה. ביקורת: אין חוסם, 1 חשוב (ציון זמני נשלח כמספר) תוקן, F33 נרשם. pytest 1040/0 נכשלו, בדיקה אחת לא הסתיימה (F32, תוקן ב-T57), docker build דולג (אין daemon). מיזוג `9a0906b` |
| 2026-12-24 | `pipeline/T48-direct-first`, `pipeline/T49-reliable-score`, `api/T51-ready-to-apply`, `dashboard/T53-pause-banner` | — | ציון אמין להגשה אוטומטית. T48: HTML ישיר לפני Jina (9 דפים: 5.6 שנ' מקומית מול 206 בענן קודם). T49: המודל כותב חוסמים לפני ציונים, `suitability_score` מחושב בקוד (60% התאמה, 40% סיכוי, תקרות). T50: עד שעה המתנה למודל הראשי, גיבוי = `provisional`. T52: ניתוח שני מ-70, הנמוך קובע. T51: `/agent/v1/jobs` מחזיר סיכוי, חוסמים ו-`ready_to_apply` (רק מודל ראשי, אחרי עדכון הפרופיל האחרון). T53: נוסח הבאנר לפי הסיבה. ביקורת: חוסם אחד (404 הפך גיבוי לראשי) ושניים נוספים, תוקנו. 40 קריאות Gemini להשוואה. pytest 996, מיזוג `bee19e3` |
| 2026-12-24 | `api/T47-agent-any-status` | — | `POST /agent/v1/jobs/{id}/status` (scope `applications:write`, בלי סכמה): כל משרה לכל סטטוס, גם `pending`/`not_relevant` וגם על סימון של המשתמש (החלטת המשתמש), `previous_status` תחת FOR UPDATE. ההוראות: הגשה עצמית של הסוכן רק בהוראה מפורשת, ברירת מחדל הכנה בלבד. מיזוג `8b2de7e`. ביקורת: אין חוסם או חשוב, 3 הערות ניסוח תוקנו |
| 2026-12-23 | `api/T46-agent-mark-applied` | — | `POST /agent/v1/jobs/{id}/applied` (scope `applications:write`, בלי סכמה): pending → הוגש ב-UPDATE מותנה, כבר הוגש → 200 בלי שינוי, לא רלוונטי → 409. מיזוג `30037c5`. ביקורת: אין חוסם או חשוב. הערה שלא תוקנה: אם המשתמש מחזיר משרה ל-pending בין ה-UPDATE ל-SELECT, מתקבל 409 בניסוח לא מדויק, בלי דריסת נתונים |
| 2026-12-23 | `api/T45-agent-jobs-read` | — | `GET /agent/v1/jobs` (scope `jobs:write`, החלטה: בלי טוקן נוסף): שלב, ציון, המלצה וסיכום עד 300 תווים, applied, agent_reason. סינונים ids/sent_by_agent/since/min_score/not_applied/limit, רשימת שדות קבועה. ביקורת: אין חוסמים, סבב אחד (ids ארוך → 500, בדיקת טוקן ראשי). סיכון שנשאר: `job_summary_hebrew` הוא טקסט חופשי של Gemini. מדריך מלא: `data/manus-guide.html`. מיזוג `b657e7e` |
| 2026-12-23 | `api/T44-agent-reason` | — | עמודה additive `jobs.agent_reason`: ההסבר של הסוכן למה שלח משרה, לא מתאפס בפעולה ידנית (בניגוד ל-`agent_note`). חוזר ב-/api/results, /api/jobs/{id}, /agent/v1/applications. דשבורד: בלוק "למה הסוכן שלח", סימון "מהסוכן". בלי ביקורת (שינוי additive קטן, נבדק ע"י המתאם). מדריך עבודה עם Manus: `data/manus-playbook.html` (ב-gitignore). מיזוג `8a605e0` |
| 2026-12-22 | `api/T43-agent-jobs` | — | `POST /agent/v1/jobs`: Manus שולח קישורים/הודעות (found_by user/agent, note), דרך `ingest_text(source="agent")`, scope חדש `jobs:write` (SET DEFAULT בלבד, טוקנים קיימים לא שונו), 422 מעל 20 קישורים, 429 מעל 50 ליממה. תג "הערת סוכן", משימת חיפוש יזום במסך החיבור. ביקורת: אין חוסמים, 2 חשובות → F24/F25. verifier 756/0/0. מיזוג `116c7e5` |
| 2026-12-21 | `api/T40-agent-instructions`, `dashboard/T41-manus-message` | — | T40: `GET /agent/v1/instructions` (markdown פתוח מ-`src/agent_instructions.md`, כתובת לפי Host) ו-`/agent/v1/openapi.json` (רק נתיבי הסוכן), `no-store` + `Vary` (ביקורת: cache poisoning). T41: שדות מוכנים להעתקה ל-Manus במסך חיבור סוכן. T42: `docs/manus-setup.md` מקוצר. מיזוגים `443ad61`, `2f2df97` |
| 2026-12-21 | `api/T37-agent-tokens`, `dashboard/T38-agent-connect`, `infra/T39-manus-guide` | — | חיבור Manus: טוקני סוכן מוגבלים (`agent_tokens`, hash בלבד, ביטול), `/agent/v1` (קריאת הגשות ועדכון סטטוס עם הערה), מסך "חיבור סוכן" בפרופיל, `docs/manus-setup.md`. ביקורת: אין חוסמים, סבב אחד על 2 הערות (שמירת הערה, איפוס בעדכון ידני). מיזוגים `b0d3266`, `cc433a6`, `1659fd7` |
| 2026-12-14 | `dashboard/T35-logo-smooth` | — | T35: לוגו "תיק עם וי" (`public/logo.svg` כמקור, maskable נפרד, apple-touch מלא). T36: החלטה בלי לחכות לרענון (`localEdits` מונע דריסה של אופטימי), B3 אנימציית יציאה, משוב לחיצה. מיזוג `a31859b`. נבדק בדפדפן מול המוק |
| 2026-12-13 | `infra/B5-mock-api` | — | B5: `scripts/mock_api.py` (מוק בזיכרון, פורט 8765), `.claude/launch.json` במעקב (mock-api, dashboard-mock; בלי api), `tests/test_mock_api.py` אוכף נתיב במוק לכל קריאה ב-`taskService.js`. מיזוג `32255d2`. נבדק בדפדפן מול המוק |
| 2026-12-12 | `dashboard/T33-failed-retry-stale-applications` | — | T33 (B1) + T34 (B2), מיזוג `29f9a8b`. sonnet אחד, בלי ביקורת (S, בלי נקודת סיכון) |
| 2026-11-25 | `redesign` | — (fast-forward, באישור המשתמש) | `main` = `ca3c3fa`. כולל את התיקונים Workday 403 וניקוי הכותרת |
| 2026-11-26 | `feat/whatsapp-bot`, `feat/telegram-bot` | — (merge, באישור המשתמש "תעשה מרג להכל") | 418 בדיקות עברו. כבויים עד שמגדירים את המשתנים |
| 2026-12-02 | מצב חסכוני: `api/T24-docs-profile-errors`, `dashboard/T26-manual-link-field` (בלי ביקורת, sonnet) | — | `main` = `ebc5e44`. F23 נדחה (HireMeTech, לבקשת המשתמש) |
| 2026-12-02 | גל 5: `dashboard/T23-console-error-scrub` | — (מיזוג מקומי, באישור התוכנית) | `main` = `bf15257` |
| 2026-12-02 | גל 4: `api/T17-archive-retention`, `infra/T7-docs`, `api/T13-light-results` | — (מיזוג מקומי, באישור התוכנית) | `main` = `7172469`, נפרס. 604 בדיקות. `ARCHIVE_RETENTION_DAYS=90` הוגדר ב-Render דרך ה-Blueprint |
| 2026-12-02 | גל 3: `infra/T15-python312`, `api/T5-manual-url`, `api/T10-profile-updated-at` | — (מיזוג מקומי, באישור התוכנית) | `main` = `7b85544`, נפרס, CI ירוק. 546 בדיקות. migration additive על profile |
| 2026-12-02 | גל 2: `api/T12a-console-dev-only`, `api/T4-404-literal`, `dashboard/T22-handle-404`, `pipeline/T11-T21-script-hermetic-tests` | — (מיזוג מקומי, באישור התוכנית) | `main` = `a12e0c5`, נפרס, CI ירוק. 514 בדיקות |
| 2026-12-02 | גל 1: T20, `infra/T6-ci` (squash), `api/T2-local-host-health`, `pipeline/T14-thread-timeout` | — (מיזוג מקומי, באישור התוכנית) | `main` = `9b56c45`, נפרס ב-Render, CI ירוק. 453 בדיקות |
| 2026-11-26 | `fix/e2e-titles` | — (fast-forward, באישור המשתמש לתקן באגים ולהעלות) | `main` = `a8b7da1`, נפרס ב-Render |
