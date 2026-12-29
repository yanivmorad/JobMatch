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

## מצב נוכחי (2026-12-29)
- **פרודקשן:** Render (Docker, Free, Frankfurt) + Neon. `main` = הגרסה החיה (T48–T57, פריסה 2026-12-29). `/health` ok, 4 workers. CI ב-GitHub Actions.
- **מה עובד:** הדבקת הודעות וואטסאפ → חילוץ קישורים → סריקה → ניתוח Gemini → ציון, המלצה וחוסמים. דשבורד PWA לטלפון:
  דף משרה אחד מכל מסך, back כמו באפליקציה, פיד בלי משרות שטופלו, משרה בלי סימון 7 ימים → ארכיון, ארכיון נמחק אחרי 90 יום,
  ביטול אחרי "הגשתי"/"לא רלוונטי", "נסה שוב" ראשי למשרה שנכשלה (T33), סימון הגשה בלי עדכון 14+ יום (T34). לוגו תיק עם וי (T35), אנימציית יציאה ומשוב לחיצה (T36). חיבור Manus לעדכון סטטוס הגשות מהמייל (T37-T39, `docs/manus-setup.md`), ושליחת משרות מ-Manus: קישורים מהמשתמש או חיפוש יזום לפי קריטריונים (T43, `POST /agent/v1/jobs`, scope `jobs:write`, 20 לבקשה / 50 ליממה). ההסבר של Manus למה שלח משרה נשמר ב-`agent_reason` ולא מתאפס (T44). Manus רואה ציון, המלצה, סיכום ומצב של משרות (T45, `GET /agent/v1/jobs`, אותו scope), ומסמן "הוגש" אחרי שהמשתמש אמר ששלח (T46, `POST /agent/v1/jobs/{id}/applied`). הסוכן (המשתמש קורא לו גם Muse) מעביר כל משרה לכל סטטוס (T47, `POST /agent/v1/jobs/{id}/status`). ההוראות המלאות למשתמש: `data/manus-guide.html` (מקומי, לא בריפו). פיתוח דשבורד בלי שרת: `mock-api` + `dashboard-mock` ב-launch.json (B5). בוטים (וואטסאפ, טלגרם) מוכנים וכבויים עד שהמשתמש מגדיר אותם.
- **ממתין לאישור המשתמש (לא בפרודקשן):** T58–T65 על `claude/pensive-hawking-kdncln`. הגשות נשמרות לתמיד עם ציר זמן וסיכום,
  מסך "נבחרות" שמוצא משרות בלוחות גיוס של חברות במעקב, ושכר / תנאים / שדרוג בכל ניתוח חדש. כולל migration additive.
- **בדיקות:** ~1808 pytest (הרמטיות: בלי מפתחות, DB אמיתי ורשת), Node ל-`tests/js`, lint, build, docker build.
- **היסטוריה:** משימות T0–T31 וממצאים F1–F26 שנסגרו: `docs/BOARD-archive.md`.

## משימות פתוחות
| מזהה | P | משימה | בעלים | סטטוס | תלוי ב | ענף / PR |
|---|---|---|---|---|---|---|
| T15 | P2 | Python 3.12 ב-venv | infra-dev | חלקי: CI בודק שאין לוגים ב-bundle, תיעוד 3.12, `.venv*/` ב-gitignore – מוזג ונפרס (`7b85544`). **חסום:** התקנת Python 3.12 מקומית מחכה לאישור UAC של המשתמש; ה-venv המקומי עדיין 3.10 | T6 | `infra/T15-python312` |
| T58 | P1 | זיכרון הגשות: `application_events` (טריגר), סיכום תוצאות, הגשה לא נמחקת | api-dev | מוכן, ממתין לאישור פריסה | | `docs/handoff/T58.md` |
| T59 | P1 | מסך ההגשות כזיכרון קבוע, ציר זמן בדף המשרה, ארכיון רק למה שלא הוגש | dashboard-dev | מוכן, ממתין לאישור פריסה | T58 | `docs/handoff/T59.md` |
| T60, T65 | P1 | קריאת לוחות גיוס (`job_boards.py`) ורשימת התחלה של 40 חברות | pipeline-dev | מוכן, ממתין לאישור פריסה | | `docs/handoff/T60.md`, `T65.md` |
| T61 | P1 | מנוע המשרות הנבחרות: מעקב, סריקה יומית, מיון, אישור לסוכן | api-dev | מוכן, ממתין לאישור פריסה. **revert רק לפי "חזרה לגרסה קודמת" ב-handoff** | T58, T60, T63 | `docs/handoff/T61.md` |
| T62 | P1 | מסך "נבחרות", הגדרות והפעלה ראשונה | dashboard-dev | מוכן, ממתין לאישור פריסה | T61 | `docs/handoff/T62.md` |
| T63, T64 | P1 | כיווני תפקיד ומיון מועמדות; שכר, תנאים וצעד בקריירה בניתוח | pipeline-dev | מוכן. חסר: בדיקה מול Gemini אמיתי (באישור) | | `docs/handoff/T63.md`, `T64.md` |
| T32 | P2 | F23: Chromium יתום אחרי timeout של HireMeTech (תקציב זמן פנימי ב-click-through) | pipeline-dev | ממתין – HireMeTech בהמתנה לבקשת המשתמש | טוקן HireMeTech | |

## רעיונות לשיפור (לא מתוכנן; המתאם מציע למשתמש כשרלוונטי)
| # | רעיון | תחום | גודל |
|---|---|---|---|
| B4 | פתיחת משרה תיחשב "נגיעה" ותדחה את הירידה מהפיד (עמודה additive + נתיב) | api + dashboard | M |
| B7 | חלקות, שארית מ-T36 (`docs/handoff/T36.md`): אנימציית יציאה כשדף המשרה נסגר, CLS 0.028 בהדבקה, טאב הפרופיל נטען מחדש בכל כניסה | dashboard | S |
| B8 | `?v=` לאייקונים ב-manifest (שבירת cache של PWA): דורש להתיר `?` ב-`tests/test_dashboard_mobile.py` | dashboard | XS |
| B9 | לייצא את `API_ORIGIN` מ-`taskService.js` ולהחליף את השכפול ב-`dashboard/src/utils/agentApi.js` (T38); במוק הערת סוכן גם על הגשה פעילה | api + dashboard | XS |
| B10 | ממשק Manus, שלב 2 ((א) ציונים ל-Manus נעשה ב-T45): (ב) קריטריוני חיפוש בדשבורד ש-Manus קורא משם; (ג) Webhook מ-JobMatch ל-Manus על ציון גבוה (תלוי בתשובות Manus, סוד חדש ב-Render). ממתין לתשובות המשתמש מ-Manus (`data/manus-playbook.html`) | api + dashboard | M |
| B11 | הגשה חצי-אוטומטית דרך Manus. **(א) נבחר ונכתב 2026-12-23** ב-`data/manus-guide.html` (מקומי, בלי קוד): לפי בקשה, Manus מכין טיוטת Gmail או ממלא טופס ועוצר לפני "שלח"; המשתמש שולח. לא נוסה מול Manus אמיתי. אחרי שהמשתמש אומר ששלח, Manus מסמן "הוגש" (T46). המשתמש רוצה בהמשך שהסוכן יגיש בעצמו: ההוראות בשרת כבר תומכות (T47), מופעל רק בהוראה של המשתמש לסוכן. (ב) חילוץ דרך ההגשה (מייל/טופס) ב-Gemini + סכמה: רק אם Manus יתקשה למצוא אותה | manus / api + pipeline | (ב) M |
| B6 | בדיקה על מכשיר אמיתי: התקנה, back ב-Android/iOS, מקלדת (המשתמש) | — | — |

## ממצאים פתוחים
| # | ממצא | איפה | משימה |
|---|---|---|---|
| F23 | ב-resolver של HireMeTech (Playwright) ה-timeouts הפנימיים (~108 שנ') ארוכים מ-`RESOLVE_TIMEOUT_SECONDS` (60): Chromium יתום רץ במקביל למשרה הבאה, ו-`requests.Session` משותף. רלוונטי רק כש-Playwright פעיל. שינוי התנהגות: ממתין להחלטה | `src/scraper_service/resolvers.py` | — |
| F24 | מכסת 50/יממה של `POST /agent/v1/jobs` מוגנת ב-`asyncio.Lock` בזיכרון: תקין בתהליך uvicorn אחד, נפרץ אם יהיו כמה workers/מופעים. אין בדיקה לבקשות מקבילות | `src/routes/agent_routes.py` | — |
| F25 | ב-`POST /agent/v1/jobs` ההכנסה וכתיבת `agent_note` הן שני שלבים: שגיאת DB באמצע משאירה משרות בלי הערה. (החלק השני, מחיקת ההסבר בפעולה ידנית, נפתר ב-T44: `agent_reason`) | `src/routes/agent_routes.py`, `src/db/jobs_repository.py` | — |
| F27 | תוצאת `provisional` (מודל גיבוי) לא מנותחת שוב לבד כשהמודל הראשי חוזר. גם שמירת פרופיל מבטלת `ready_to_apply` של כל המשרות, והוא חוזר רק בניתוח מחדש | `src/workers/worker_manager.py` | — |
| F28 | פער בין שני ניתוחים של אותה משרה: יעד 5 לא הושג (נמדד עד 13). אפשרויות: `temperature: 0`, ביטול ההעלאה ל-`score_min`. מדידה נקייה: 20+ קריאות Gemini, דורשת אישור | `src/engine.py`, `scripts/compare_scoring.py` | — |
| F29 | משרה 49 (Manual QA) קיבלה 85 בענן, ולא שוחזר עם ההקשר המקומי (65). לבדוק מול המשתמש אם ה-context בענן שונה | פרופיל בענן | — |
| F30 | 404 מהקריאה הישירה סופי: אתר SPA שמחזיר 404 ומרנדר ב-JavaScript יסומן כמשרה שהוסרה | `src/scraper_service/scraper.py` | — |
| F31 | `scripts/mock_api.py` לא מכיר את שדות T51, ולא את `score_status` ו-`/queue` (T54, T55) | `scripts/mock_api.py` | — |
| F33 | קישור מהסוכן שמתגלה כ-`DUPLICATE` אחרי הפענוח: הסוכן לא מקבל את ה-id או הציון של המשרה המקורית. כיוון: שדה `duplicate_of` | `src/routes/agent_routes.py`, `src/db/jobs_repository.py` | — |
| F34 | הסורק לא בודק לאן DNS של קישור מצביע (למשל `127.0.0.1.nip.io`): קישור יכול להפנות אותו לכתובת פנימית. קיים גם לקישורים שמודבקים, לא רק ל-T61 | `src/scraper_service/`, `src/services/discovery.py` | — |
| F35 | משרה שהמערכת מצאה, והסוכן שולח בקישור בלי מזהה (לינקדאין, HireMeTech שלא פוענח, אתר חברה כשהמודעה נשמרה מ-comeet.com) או אחרי שהחברה הוסרה מהמעקב, לא מזוהה כאותה משרה ולא דורשת אישור | `src/db/jobs_repository.py` | — |
| F36 | "הגיעו לשיחה או לראיון" בסיכום נספר גם אחרי תיקון של טעות אחורה (T58) | `src/db/jobs_repository.py` | — |

## החלטות
- 2026-12-29 הכול נשאר בחינם: בלי שירות בתשלום, בלי טריגר חיצוני. הסריקה היומית רצה כשהשרת ער.
- 2026-12-29 הגשה (סטטוס הגשה או `applied_at`) לא נמחקת אוטומטית ולא ב"ניקוי": הניקוי הוא לשולחן. מחליף, לגבי הגשות, את ההחלטות מ-2026-11-25 על `DELETE /api/history` ועל 90 יום.
- 2026-12-29 הסוכן לא מגיש למשרה שהמערכת מצאה לפני אישור בדשבורד. משרה שהמשתמש שלח בעצמו היא בקשה שלו, גם אם המערכת מצאה אותה קודם.
- 2026-12-29 ירדו מהתוכנית: חבילת הגשה, הגשה אוטומטית מלאה, תוסף דפדפן, כיול הציון והכנה לראיון.
- 2026-12-29 הסוכן מביא למשתמש רק ציון סופי, בדוח אחד אחרי שכל המשרות הסתיימו. אין לחץ זמן. ציון זמני לא נשלח אליו כמספר.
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

## חסמים ושאלות פתוחות (אצל המשתמש)
- **טוקן HireMeTech** ב-Render פג ב-2026-12-02: קישורי HireMeTech לא נפתרים עד שמחליפים (`HIRE_ME_TECH_TOKEN`, JWT ל-7 ימים). בהמתנה לבקשת המשתמש.
- **Python 3.12 מקומי (T15):** `winget install -e --id Python.Python.3.12` + אישור UAC, ואז החלפת ה-venv (README, "Without Docker").
- **בוטים:** וואטסאפ כבוי עד 5 משתני `WHATSAPP_*` (`docs/whatsapp-setup.md`), טלגרם עד `TELEGRAM_BOT_TOKEN` (`docs/telegram-setup.md`).
- **Manus:** ליצור טוקן בדשבורד (פרופיל ← חיבור סוכן), להעתיק את השדות המוכנים ל-Custom API ב-Manus. ההוראות ל-Manus: `/agent/v1/instructions`. חיבור אמיתי לא נבדק. מאז T43 צריך טוקן חדש: לבטל את הישן ולהגדיר לפי `data/manus-guide.html`. 7 שאלות ל-Manus בדף (Custom API באוטומציות, Webhook, ירושת הוראות פרויקט) חוסמות את B10 (טוקן מלפני כן בלי `jobs:write` מסומן "טוקן ישן").
- **מגבלות Gemini** המדויקות רק ב-AI Studio אחרי התחברות.

## תשתית (עובדות קבועות)
- Neon: פרויקט `jobmatch`, branch `production`, Frankfurt, Free. Render: Blueprint `jobmatch`, Docker ב-Free, `region: frankfurt`.
  ה-workspace מכיל גם שירותים אחרים: 750 השעות החינמיות משותפות. כתובת ומזהה השירות: `.claude/deploy.local.json` (לא בריפו).
- הפרופיל נכנס דרך מסך הפרופיל (לא משתני סביבה). `API_TOKEN` הוחלף 2026-11-26. ב-Render מוגדר `ARCHIVE_RETENTION_DAYS=90`.
- שמות משתני הסביבה ב-Render לא נקראים דרך ה-MCP: בודקים בעמוד השירות.
- בדיקת CI בלי `gh` (API ציבורי) נחסמת מהר ב-rate limit: המשתמש בודק בלשונית Actions.

## יומן מיזוגים
בארכיון: `docs/BOARD-archive.md`. רשומות חדשות מכאן:
| תאריך | ענף | PR | הערות |
|---|---|---|---|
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
