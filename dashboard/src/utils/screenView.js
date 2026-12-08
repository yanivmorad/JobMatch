// לוגיקה קטנה של מסכי הארכיון, ההגשות והקליטה (T31b). נבדקת ב-Node: tests/js/screen_view.test.mjs
import { relativeTime } from './jobView.js';
import { STATUS_CONFIG } from '../constants/statusConfig.js';

// למה המשרה בארכיון, ומתי נסגרה (updated_at = זמן הכניסה לארכיון, T17)
export const closeReason = (job, now = Date.now()) => {
  let kind;
  let label;
  if (job.user_action === 'stale') { kind = 'stale'; label = 'ירדה מהפיד'; }
  else if (job.application_status === 'not_relevant') { kind = 'not_relevant'; label = 'לא רלוונטי'; }
  else if (job.application_status === 'rejected' || job.application_status === 'ghosted') {
    kind = job.application_status;
    label = `הגשה נסגרה (${STATUS_CONFIG[kind].label})`;
  } else { kind = 'other'; label = 'בארכיון'; }
  const when = relativeTime(job.updated_at, now);
  return { kind, label, when, text: when ? `${label} · ${when}` : label };
};

// הארכיון ממוין לפי זמן הסגירה, האחרונה למעלה
export const sortByClosed = (jobs) =>
  [...jobs].sort((a, b) => (Date.parse(b.updated_at) || 0) - (Date.parse(a.updated_at) || 0));

// כפתור הקיפול של כשלונות הקליטה: "3 נכשלו – הצג"
export const failedToggleLabel = (count, open) =>
  `${count} ${count === 1 ? 'נכשלה' : 'נכשלו'} – ${open ? 'הסתר' : 'הצג'}`;

// הודעת שגיאת חיבור. את ההוראה למפתח (הפקודה) מציגים רק בפיתוח
export const DEV_SERVER_COMMAND = 'python src/server.py';
export const connectionErrorHint = (dev = false) =>
  (dev ? 'ודא שהשרת המקומי רץ ונסה שוב.' : 'בדוק את החיבור לאינטרנט ונסה שוב.');
