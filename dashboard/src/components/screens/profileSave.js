// לוגיקה טהורה של מסך הפרופיל (בלי React), כדי שתיבדק ב-Node: tests/js/profile_save.test.mjs.

import { describeError } from '../../utils/errorLog.js';

const FIELDS = ['resume', 'context'];

// שומר רק שדה שנערך, כדי ש"עודכן לאחרונה" לא יזוז בשדה שלא נגעו בו.
// allSettled: כשאחד נכשל, השדה שנשמר עדיין מקבל את התוכן והזמן החדשים.
// מחזיר { saved: {key: content}, updatedAt: {key: iso|null}, failed: [key] } רק לשדות שנשלחו.
export async function saveDirtyFields(values, dirty, savers) {
  const keys = FIELDS.filter((key) => dirty[key]);
  const results = await Promise.allSettled(keys.map((key) => savers[key](values[key])));
  const out = { saved: {}, updatedAt: {}, failed: [] };
  results.forEach((result, i) => {
    const key = keys[i];
    if (result.status === 'fulfilled') {
      out.saved[key] = values[key];
      out.updatedAt[key] = result.value?.updated_at ?? null;
    } else {
      console.error(`Error saving profile ${key}:`, describeError(result.reason));
      out.failed.push(key);
    }
  });
  return out;
}

// השרת מחזיר מיקרו-שניות (".100995Z"). Date מחויב לפרש רק אלפיות, ולכן חותכים לשלוש ספרות.
export function normalizeIso(value) {
  return String(value).replace(/(\.\d{3})\d+/, '$1');
}

// תאריך ושעה עבריים, תמיד בשעון ישראל (לא לפי אזור הזמן של הדפדפן)
const updatedFmt = new Intl.DateTimeFormat('he-IL', {
  dateStyle: 'short',
  timeStyle: 'short',
  timeZone: 'Asia/Jerusalem',
});

// null כשאין ערך או כשלא הצליח להתפרש. המסך מבחין בין השניים: "לא נשמר עדיין" רק כשאין ערך.
export function formatUpdatedAt(value) {
  if (value == null || value === '') return null;
  const date = new Date(normalizeIso(value));
  return Number.isNaN(date.getTime()) ? null : updatedFmt.format(date);
}
