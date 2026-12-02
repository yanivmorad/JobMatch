// שגיאות API שהדשבורד מטפל בהן במיוחד. בלי React ובלי axios, כדי שייבדק ב-Node
// (tests/js/api_errors.test.mjs).
//
// 404 על משרה: השרת מחזיר אותו כשהמשרה כבר לא קיימת (נמחקה בטאב אחר, בטלפון, או ע"י התחזוקה)
// ב-delete, action, application-status, manual-update, manual-content ו-retry.

export const JOB_GONE_MESSAGE = 'המשרה כבר לא קיימת (אולי נמחקה ממקום אחר). הרשימה עודכנה.';

// שגיאת axios עם תשובת 404 מהשרת. שגיאת רשת (אין response) אינה 404.
export const isNotFound = (error) => error?.response?.status === 404;

// מחיקה: 404 פירושו שהמשרה כבר לא קיימת - בדיוק מה שרצינו. שאר השגיאות נזרקות הלאה.
export const deleteAllowingNotFound = async (deleteFn) => {
  try {
    await deleteFn();
    return 'deleted';
  } catch (error) {
    if (isNotFound(error)) return 'already_gone';
    throw error;
  }
};

// ההודעה למשתמש אחרי פעולה שנכשלה: על 404 - שהמשרה לא קיימת, אחרת ההודעה הרגילה של הפעולה
export const actionErrorMessage = (error, fallback) => (isNotFound(error) ? JOB_GONE_MESSAGE : fallback);
