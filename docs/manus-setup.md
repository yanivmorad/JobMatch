# חיבור Manus: עדכון סטטוס הגשות מהמייל

Manus הוא סוכן AI שמחובר לג'ימייל שלך. החיבור נותן לו לקרוא את רשימת ההגשות ב-JobMatch, למצוא במייל
תשובות של חברות, ולעדכן את סטטוס ההגשה. הקוד: `/agent/v1` ב-`src/routes/`, הטוקנים בטבלת `agent_tokens`.

בכל מקום כאן `<service>` הוא כתובת השירות שלך ב-Render (בלי הכתובת האמיתית בקבצי הריפו).

## 1. מה החיבור עושה ומה לא
- **רואה:** רק את רשימת ההגשות: שם משרה, חברה, קישור, תאריך הגשה, סטטוס, והערה אחרונה של הסוכן.
- **יכול:** לעדכן סטטוס הגשה (`applied`, `phone_screen`, `interview`, `rejected`, `ghosted`) ולצרף הערה קצרה.
  `rejected` ו-`ghosted` מעבירים את המשרה לארכיון.
- **לא יכול:** למחוק, להוסיף משרות, לראות קורות חיים, פרופיל, תיאורי משרות או ניתוחים. אין שום נתיב אחר.
- הטוקן של הסוכן לא עובד ב-`/api`, והטוקן הראשי לא עובד ב-`/agent/v1`.
- הטוקן ניתן לביטול בכל רגע (סעיף 5).

## 2. יצירת טוקן ב-JobMatch
1. בדשבורד: **פרופיל ← חיבור סוכן ← יצירת טוקן**.
2. הטוקן (מתחיל ב-`jmag_`) מוצג **פעם אחת**. מעתיקים אותו מיד. לא מדביקים אותו בצ'אט ולא בקבצים בריפו.
   אם אבד: מבטלים ויוצרים חדש.

## 3. הגדרה ב-Manus
המסך (נכון ל-https://manus.im/features/connectors; ייתכן שהממשק השתנה, חפש Connectors ← Create ← Custom API):
1. **Connectors ← Create ← Custom API**.
2. **Name:** `JobMatch`.
3. **Secret name:** למשל `JOBMATCH_AGENT_TOKEN`.
4. **Value:** הטוקן מהסעיף 2.
5. **Note:** מדביקים את הטקסט מסעיף 4 (זה השדה שבו Manus מקבל הסבר איך ומתי להשתמש ב-API).

הטוקן נשלח באחת משתי דרכים (שתיהן נתמכות בשרת), ובטקסט שלמטה זה כתוב ל-Manus:
`Authorization: Bearer <token>` או `X-API-Key: <token>`.

## 4. טקסט להדבקה בשדה Note
החלף את `<service>` בכתובת האמיתית של השירות שלך לפני ההדבקה.

```
JobMatch API: tracks the user's job applications. Use it to update the status of an application
when the user's Gmail contains a reply from the company.

Base URL: https://<service>/agent/v1
Auth: send the secret JOBMATCH_AGENT_TOKEN on every request, either as
  "Authorization: Bearer <token>" or as "X-API-Key: <token>".
A wrong or revoked token returns 401. The service may be asleep: the first request can take a minute.

Always do this in order:
1. GET /application-statuses  -> list of allowed statuses with descriptions. Read them first.
   Example: [{"value":"applied","label":"...","description":"..."}, {"value":"interview", ...}]
2. GET /applications  (optional filter: ?status=applied)  -> submitted applications, newest first.
   Example item:
   {"id":42,"title":"Backend Developer","company":"Acme","url":"https://acme.example/jobs/42",
    "applied_at":"2026-11-20T10:15:00+00:00","application_status":"applied",
    "agent_note":null,"agent_updated_at":null}
3. For each relevant email, update that application:
   POST /applications/{id}/status
   Body: {"status":"rejected","note":"Rejection email from Acme HR","evidence_date":"2026-12-01"}
   - status (required): one of the values from /application-statuses. Others return 422.
   - note (optional): up to 500 characters, longer returns 422.
   - evidence_date (optional): the email date, format YYYY-MM-DD.
   Response 200: the updated application. 404: the application does not exist.

Matching an email to an application:
- Match by company name and/or the sender's domain, and by the job title.
- The email must be dated AFTER the application's applied_at.
- If more than one application could match, or you are not sure, do not update; report it to the user.

When to update:
- "rejected": only for an explicit rejection.
- "interview" or "phone_screen": only when there is an actual invitation or scheduling of it.
- An automatic acknowledgement ("we received your application") does NOT change the status.
  At most add a note while keeping the current status.
- When in doubt, do not update. Tell the user what you found instead.

Notes:
- Keep "note" short (max 500 chars): the email date and a one-line summary.
- Do not copy the whole email. Do not include personal details of recruiters beyond the company name.

Boundaries:
- Do not send emails and do not reply to companies.
- Do not act outside this API without asking the user first.
- This API cannot delete anything and has no other endpoints.
```

## 5. משימה לדוגמה ותזמון
משימה שאפשר לתת ל-Manus:

> עבור על המיילים מהשבועיים האחרונים, מצא תשובות של חברות להגשות ב-JobMatch (Connector: JobMatch), ועדכן את
> הסטטוס לפי ההוראות בהערה של החיבור. בסוף סכם לי מה עודכן ומה לא היה בטוח.

תזמון: בדף ה-Connectors של Manus יש קישור כללי ל-Automations ("Put your connected apps to work on a schedule").
לא בדקתי איך מגדירים שם משימה חוזרת, ולא אם היא עובדת עם Custom API. חפש ב-Manus ← Automations
(ייתכן שהממשק השתנה). בינתיים אפשר להריץ את המשימה ידנית.

## 6. ביטול ותקלות
**ביטול:** בדשבורד ← פרופיל ← חיבור סוכן ← ביטול ליד הטוקן. הוא נחסם מיד. אחר כך מוחקים או מעדכנים את ה-Connector ב-Manus.

| קוד | סיבה |
|---|---|
| `401` | טוקן שגוי, חסר או מבוטל, או שהודבק הטוקן הראשי של הדשבורד. יוצרים טוקן חדש ומעדכנים את ה-Value ב-Manus |
| `403` | לטוקן אין את ההרשאה הדרושה (קריאה או כתיבה) |
| `404` | המשרה לא קיימת או שלא הוגשה אליה (`Application not found`). מוודאים את ה-`id` מ-`GET /applications` |
| `422` | סטטוס לא חוקי (`pending` ו-`not_relevant` לא מותרים לסוכן), הערה מעל 500 תווים או `evidence_date` לא בפורמט `YYYY-MM-DD` |
| תשובה איטית | Render החינמי ישן אחרי 15 דקות. הבקשה הראשונה מעירה אותו ויכולה לקחת דקה |
