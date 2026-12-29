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
- **מה עובד:** הדבקת הודעות וקישורים → פענוח → סריקה → Gemini → ציון, המלצה וחוסמים. דשבורד PWA, ארכיון אוטומטי (7 ימים, מחיקה אחרי 90),
  מעקב הגשות. סוכן חיצוני (Manus, המשתמש קורא לו גם Muse) עובד דרך `/agent/v1`: ההוראות שלו ב-`src/agent_instructions.md`, ומקבל רק ציון סופי.
  בוטים (וואטסאפ, טלגרם) מוכנים וכבויים. פיתוח דשבורד בלי שרת: `mock-api` + `dashboard-mock` ב-launch.json. פירוט לפי משימה: הארכיון.
- **ממתין לאישור המשתמש (לא בפרודקשן):** T58–T65 על `claude/pensive-hawking-kdncln`. הגשות נשמרות לתמיד עם ציר זמן וסיכום,
  מסך "נבחרות" שמוצא משרות בלוחות גיוס של חברות במעקב, ושכר / תנאים / שדרוג בכל ניתוח חדש. כולל migration additive.
- **בדיקות:** ~1808 pytest (הרמטיות: בלי מפתחות, DB אמיתי ורשת), Node ל-`tests/js`, lint, build, docker build.
- **היסטוריה:** משימות וממצאים שנסגרו, יומן המיזוגים ומה נבנה בכל משימה: `docs/BOARD-archive.md`. מחפשים שם לפי מזהה, לא קוראים את כולו.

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
רק ב-`docs/BOARD-archive.md`. בסגירת בקשה מוסיפים שם שורה, בראש הטבלה. כאן לא כותבים היסטוריה.
