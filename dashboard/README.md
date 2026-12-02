# הדשבורד של JobMatch

ממשק הניהול: קליטת הודעות משרות וקישורים, מעקב אחרי הצינור (resolve, scrape, AI), הציונים
והניתוח, מעקב הגשות, ארכיון, ועריכת הפרופיל (קורות חיים והקשר אישי). React 19, Vite ו-Tailwind 4,
בעברית ומימין לשמאל. תיאור הפרויקט כולו, הרצה ופריסה: [`README.md`](../README.md) בשורש.

## הרצה

```bash
cd dashboard
npm ci            # פעם אחת, מ-package-lock.json
npm run dev       # http://localhost:5173, מדבר עם השרת המקומי ב-http://localhost:8000
npm run lint      # ESLint (ה-CI מריץ עם --max-warnings=0)
npm run build     # dist/: השרת מגיש אותה ב-/ (ראו DASHBOARD_DIR ב-README הראשי)
```

השרת צריך לרוץ בנפרד (`run_server.bat` או `python src/server.py`). ב-Docker וב-Render לא מריצים
את Vite: ה-Dockerfile בונה את הדשבורד, והשרת מגיש אותו מאותה כתובת כמו ה-API.

## כתובת השרת והטוקן

- **`VITE_API_URL`** (בזמן build, לא בזמן ריצה): הכתובת של השרת, בלי `/api`.
  - לא מוגדר: ב-`npm run dev` הכתובת היא `http://localhost:8000`, וב-build הכתובת שממנה הדשבורד
    נטען (השרת מגיש אותו בעצמו).
  - מחרוזת ריקה: תמיד אותה כתובת. כך ה-Dockerfile בונה.
  - כתובת מלאה: לדשבורד שמתארח בנפרד מהשרת. אז צריך גם `CORS_ORIGINS` בשרת.
- **הטוקן** (`API_TOKEN` של השרת) לא נבנה לתוך ה-JS. הדשבורד מבקש אותו פעם אחת ושומר אותו
  ב-`localStorage` של הדפדפן. תשובת 401 מחזירה למסך הזנת הטוקן.

## איפה מה

| קובץ | מה |
|---|---|
| `src/services/taskService.js` | **החוזה מול השרת:** כל קריאות ה-API עוברות כאן. נתיב חדש או שינוי בתשובה מתעדכנים כאן, ב-`src/models/job_models.py` וב-`src/routes/*` של השרת, ובטבלת ה-API ב-README הראשי, באותו commit. לוגים מפורטים של בקשות רק ב-`npm run dev` |
| `src/constants/jobStatus.js` | סטטוסי הצינור. כל ערך ב-`JOB_STATUSES` (`src/db/postgres.py`) חייב להופיע כאן בדיוק בקבוצה אחת ועם תווית |
| `src/constants/statusConfig.js` | סטטוס ההגשה (`application_status`): זהה ל-`ApplicationStatus` בשרת |
| `src/styles/tokens.css` | טוקני העיצוב: צבעים, מרווחים, ערכת בהיר וכהה (`data-theme`) |
| `src/utils/` | לוגיקה טהורה בלי React (`apiErrors.js`, `queueView.js`, `jobView.js` ועוד), שנבדקת ב-Node |
| `src/components/screens/` | המסכים (סקירה, לבדיקה, הגשות, קליטה, ארכיון, פרופיל) |
| `src/hooks/` | `useJobActions`, `useToast`, `useConfirm`, `useMediaQuery` |

## כללים

- **עברית ו-RTL** (כלל 10 ב-`AGENTS.md`): רק מאפיינים לוגיים, `ms-`/`me-`/`ps-`/`pe-`/`start`/`end`.
  לא `ml-`/`mr-`/`pl-`/`pr-`/`left`/`right`.
- **צבעים ומרווחים רק מ-`tokens.css`.** בלי hex או ערכים קבועים בקומפוננטות.
- **תלות חדשה** נכנסת ל-`package.json` ול-`package-lock.json`. חבילה שמותקנת רק בתיקיית אב עוברת
  בבנייה מקומית ונכשלת ב-Docker וב-Render.
- 404 עם `"Job not found"` אומר שהמשרה כבר לא קיימת: מטפלים בו דרך `src/utils/apiErrors.js`.

## בדיקות

הבדיקות של הדשבורד רצות מתוך `pytest` בשורש הפרויקט (אין `npm test`):

- `tests/js/*.test.mjs`: הלוגיקה ב-`src/utils/` וב-`profileSave.js`, ב-Node (`node:test`).
  `tests/test_dashboard_api_errors.py`, `test_dashboard_queue_view.py` ו-`test_dashboard_profile.py`
  מריצים אותן ומוסיפים בדיקות מבניות על הקומפוננטות.
- `tests/test_dashboard_statuses.py`: כל סטטוס של השרת מופיע ב-`jobStatus.js`, ואין רשימות סטטוסים
  כפולות בקומפוננטות.
- `tests/test_dashboard_deps.py`: כל חבילה שמיובאת מופיעה ב-`package.json`.
- `tests/test_dashboard_lint.py`: `npm run lint` נקי.
- `tests/test_dashboard_prod_logging.py`: build לתיקייה זמנית, ובדיקה שאין בו לוג של גוף בקשה או תשובה.

`test_dashboard_lint.py` ו-`test_dashboard_prod_logging.py` מדלגים בלי Node או בלי `node_modules`
(`npm ci`). ב-CI ה-job של הדשבורד מריץ את ה-lint, את ה-build ואת סריקת הלוגים בעצמו.
