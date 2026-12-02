// שגיאות API שהדשבורד מטפל בהן במיוחד. בלי React ובלי axios, כדי שייבדק ב-Node
// (tests/js/api_errors.test.mjs).
//
// 404 על משרה: השרת מחזיר אותו כשהמשרה כבר לא קיימת (נמחקה בטאב אחר, בטלפון, או ע"י התחזוקה)
// ב-delete, action, application-status, manual-update, manual-content, retry, וב-GET /jobs/{id}
// (פרטי המשרה, utils/jobDetails.js).
// כל הנתיבים האלה מחזירים את אותו detail (_job_not_found ב-src/routes/jobs_routes.py).

export const JOB_NOT_FOUND_DETAIL = 'Job not found';
export const JOB_GONE_MESSAGE = 'המשרה כבר לא קיימת (אולי נמחקה ממקום אחר). הרשימה עודכנה.';
export const JOB_STILL_EXISTS_MESSAGE = 'המשרה עדיין קיימת תחת כתובת אחרת, ולכן לא נסרקה מחדש.';

// "המשרה לא קיימת": 404 עם ה-detail של השרת. 404 אחר (כתובת API שגויה, proxy) הוא שגיאה רגילה,
// ושגיאת רשת (אין response) אינה 404.
export const isNotFound = (error) => (
  error?.response?.status === 404 && error.response.data?.detail === JOB_NOT_FOUND_DETAIL
);

// מחיקה: "המשרה לא קיימת" זה בדיוק מה שרצינו. שאר השגיאות נזרקות הלאה.
export const deleteAllowingNotFound = async (deleteFn) => {
  try {
    await deleteFn();
    return 'deleted';
  } catch (error) {
    if (isNotFound(error)) return 'already_gone';
    throw error;
  }
};

// ההודעה למשתמש אחרי פעולה שנכשלה: אם המשרה לא קיימת - זה, אחרת ההודעה הרגילה של הפעולה
export const actionErrorMessage = (error, fallback) => (isNotFound(error) ? JOB_GONE_MESSAGE : fallback);

// מה פעולה מחזירה אחרי שגיאה (true = "הסתיים", למשל לסגור דיאלוג).
// goneIsDone: לפעולה על משרה שכבר לא קיימת אין מה להמשיך (תיקון ידני של משרה שנמחקה).
export const resultAfterError = (error, { goneIsDone = false } = {}) => goneIsDone && isNotFound(error);

// --- סריקה מחדש: מחיקה ואז הוספה ---

// האם ההוספה באמת הכניסה את הקישור לתור. added: 0 / הקישור ב-skipped_urls = כבר קיים
export const rescanWasQueued = (data, url) => {
  if (!(data?.added > 0)) return false;
  const skipped = Array.isArray(data.skipped_urls) ? data.skipped_urls : [];
  return !skipped.some((s) => (typeof s === 'string' ? s : s?.url) === url);
};

// המחיקה (מאז T5) ובדיקת הכפילות בהוספה הן שתיהן לפי url או source_url, כך שבדרך כלל המחיקה
// מפנה את הדרך גם לקישור שכבר פוענח (קישור מקוצר, HireMeTech). אם ההוספה בכל זאת מוצאת משרה
// קיימת (409 לקישור בודד, או added: 0 - למשל משרה עם אותו קישור שנוספה במקביל), המשרה עדיין
// קיימת ולא נסרקה מחדש - 'still_exists', ולא הצלחה.
// service: אובייקט עם deleteJob ו-addJobUrls (taskService בדשבורד, מזויף בבדיקות).
export const rescanJob = async (service, url) => {
  await deleteAllowingNotFound(() => service.deleteJob(url));
  let data;
  try {
    data = await service.addJobUrls([url]);
  } catch (error) {
    if (error?.response?.status === 409) return 'still_exists';
    throw error;
  }
  return rescanWasQueued(data, url) ? 'queued' : 'still_exists';
};
