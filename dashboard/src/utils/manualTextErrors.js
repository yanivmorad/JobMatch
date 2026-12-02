// שגיאות של "טקסט של משרה" עם קישור (POST /api/jobs/text, url אופציונלי).
// 409 = קישור שכבר קיים, 422 = קישור לא תקין. בשני המקרים הטקסט שהודבק נשאר בשדה,
// ו-409 לא נכנס לזרימת הכפילויות (DuplicateLinkItem), כי "סריקה מחדש" שלה מוחקת את המשרה הקיימת
// ומכניסה את הקישור כמשרת web, והטקסט שהודבק הולך לאיבוד.
export const LINK_INVALID_MESSAGE = 'הקישור לא תקין';
export const LINK_EXISTS_MESSAGE = 'משרה עם הקישור הזה כבר קיימת';

// hadUrl: האם נשלח קישור. 422 בלי קישור הוא שגיאה אחרת, ולכן לא מוצגת כ"קישור לא תקין"
export const manualTextErrorMessage = (error, hadUrl) => {
  if (!hadUrl) return null;
  const status = error?.response?.status;
  if (status === 409) return LINK_EXISTS_MESSAGE;
  if (status === 422) return LINK_INVALID_MESSAGE;
  return null;
};
