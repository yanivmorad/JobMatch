// הסיכום בראש מסך ההגשות (T59), מ-GET /api/applications/stats (T58).
// לוגיקה טהורה בלי React - נבדקת ב-tests/js/application_stats.test.mjs (מורץ מ-pytest).
import { matchesOutcome } from './applications.js';

// מתחת לזה אחוז מטעה (הגשה אחת = 20%): מציגים רק מספרים
export const MIN_SAMPLE = 10;
export const SMALL_SAMPLE_TEXT = 'עוד מעט מדי נתונים';
const rateOf = (part, total) => (total >= MIN_SAMPLE ? Math.round((100 * part) / total) : null);

const BAND_LABELS = { '80+': '80 ומעלה', '60-79': '60 עד 79', '<60': 'מתחת ל-60', unknown: 'בלי ציון' };
export const bandLabel = (band) => BAND_LABELS[band] || band;

// jobs.source: מאיפה המשרה הגיעה. ערך שעוד אין לו תווית מוצג כמו שהוא
const SOURCE_LABELS = {
  web: 'הדבקה בדשבורד',
  extension: 'קישור ישיר',
  manual: 'טקסט ידני',
  whatsapp: 'וואטסאפ',
  telegram: 'טלגרם',
  agent: 'הסוכן',
  discovery: 'נבחרות',
  unknown: 'לא ידוע',
};
export const sourceLabel = (source) => SOURCE_LABELS[source || 'unknown'] || source;

// median_days_to_response: null עד שהגשה חדשה תקבל תשובה
export const medianText = (days) => {
  if (days === null || days === undefined) return null;
  const n = Math.round(days);
  if (n < 1) return 'פחות מיום';
  return n === 1 ? 'יום' : n === 2 ? 'יומיים' : `${n} ימים`;
};

// positive = הגיעה לשיחה או לראיון, גם אם נדחתה אחר כך: לא לסכם עם rejected
const groupView = (key, label) => (g) => ({
  key: g[key],
  label: label(g[key]),
  total: g.total,
  positive: g.responded_positive,
  rejected: g.rejected,
  noResponse: g.no_response,
  rate: rateOf(g.responded_positive, g.total),
});

const ANSWERED = ['phone_screen', 'interview', 'rejected'];

// null = אין מה לסכם. applications: כל ההגשות מהרשימה. השרת לא מחזיר "נענו" (responded_positive ו-rejected
// חופפים), ולכן הוא נספר מהסטטוס הנוכחי: בשיחה, בראיון או נדחתה. נענו + ללא מענה + ממתינות = הוגשו
export const statsView = (stats, applications) => {
  if (!stats?.total) return null;
  const answered = Math.min(
    applications.filter((j) => ANSWERED.includes(j.application_status)).length,
    stats.total - stats.no_response, // הרשימה יכולה להקדים לרגע את הסיכום
  );
  const groups = (list, key, label) => (list || []).filter((g) => g.total > 0).map(groupView(key, label));
  return {
    total: stats.total,
    answered,
    rejected: stats.rejected,
    noResponse: stats.no_response,
    waiting: stats.total - stats.no_response - answered,
    withdrawn: applications.filter((j) => matchesOutcome(j, 'withdrawn')).length, // השרת לא סופר אותן ב-total
    answerRate: rateOf(answered, stats.total),
    median: medianText(stats.median_days_to_response),
    byScore: groups(stats.by_score, 'band', bandLabel),
    bySource: groups(stats.by_source, 'source', sourceLabel),
  };
};

// מתי לטעון את הסיכום מחדש: כשהשרת אישר שינוי ברשימה (updated_at), לא בעדכון אופטימי שעוד לא נשמר
export const statsKey = (jobs) =>
  `${jobs.length}:${jobs.reduce((max, j) => ((j.updated_at || '') > max ? j.updated_at : max), '')}`;
