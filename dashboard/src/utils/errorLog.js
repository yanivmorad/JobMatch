// תיאור קצר של שגיאה ל-console. בלי React ובלי axios, כדי שייבדק ב-Node
// (tests/js/error_log.test.mjs).
//
// T23: console.error(..., err) הדפיס את אובייקט השגיאה של axios כמו שהוא, כולל config.data (גוף
// הבקשה: טקסט משרה, קורות חיים, הקשר אישי) ו-config.headers (Authorization עם הטוקן). לכן כל קריאה
// ל-console בדשבורד מעבירה describeError(err) ולא את השגיאה עצמה (נאכף ב-tests/test_dashboard_error_logging.py).
//
// שגיאת axios: "<METHOD> <נתיב בלי query> -> <status|network>", ו-detail של השרת אם הוא מחרוזת קצרה.
// גוף הבקשה, ה-headers, ה-params וגוף התשובה (חוץ מ-detail קצר) לא נכנסים לעולם.
// כל שגיאה אחרת: ההודעה בלבד.

const MAX_DETAIL = 120;
const MAX_MESSAGE = 200;

const isAxiosLike = (err) => Boolean(err && typeof err === 'object' && (err.isAxiosError || err.config || err.response));

// הנתיב בלבד: ה-query וה-fragment יכולים להכיל קישור משרה
const pathOnly = (url) => (typeof url === 'string' && url ? url.split(/[?#]/, 1)[0] : '?');

// detail קצר מהשרת ("Job not found"). 422 של FastAPI הוא מערך שמחזיר את הקלט, ולכן רק מחרוזת.
const shortDetail = (data) => {
  const detail = data && typeof data === 'object' ? data.detail : undefined;
  if (typeof detail !== 'string') return null;
  const flat = detail.replace(/\s+/g, ' ').trim();
  return flat && flat.length <= MAX_DETAIL ? flat : null;
};

const clip = (text) => (text.length > MAX_MESSAGE ? `${text.slice(0, MAX_MESSAGE)}…` : text);

export const describeError = (err) => {
  if (isAxiosLike(err)) {
    const method = typeof err.config?.method === 'string' ? err.config.method.toUpperCase() : '?';
    const status = err.response?.status ?? 'network';
    const detail = err.response ? shortDetail(err.response.data) : null;
    return `${method} ${pathOnly(err.config?.url)} -> ${status}${detail ? ` (${detail})` : ''}`;
  }
  if (err instanceof Error) return clip(err.message || err.name || 'Error');
  if (typeof err === 'string') return clip(err) || 'unknown error';
  return 'unknown error';
};
