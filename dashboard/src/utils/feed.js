// "הפיד" (T27): משרות חדשות שנותחו ומחכות להחלטה. כלל אחד לכל רשימה של משרות חדשות:
// מסך "לבדיקה", "הבאות בתור" בסקירה, הספירות (מחכות / מומלצות / נותחו היום) והניטור של הריצה.
// משרה שסומנה "הגשתי" / "לא רלוונטי", או שירדה מהפיד אחרי 7 ימים בלי סימון (user_action='stale'
// מהשרת), לא חוזרת לפיד - גם אם is_archived או application_status עוד לא התעדכנו (למשל אחרי retry).
// לוגיקה טהורה בלי React - נבדקת ב-tests/js/feed.test.mjs (מורץ מ-pytest).
import { PIPELINE_STAGES, STATUS_CONFIG } from '../constants/statusConfig.js';
import { verdictOf } from './jobView.js';

export const STALE_REASON = 'ירדה מהפיד – 7 ימים בלי סימון';

const DECIDED_ACTIONS = ['applied', 'ignored', 'stale'];

const undecided = (job) =>
  (!job.application_status || job.application_status === 'pending') && !DECIDED_ACTIONS.includes(job.user_action);

// משרה שהמערכת מצאה לבד (T62) נכנסת לפיד רק כשההמלצה "להגיש". השאר נשארות להשוואה במסך "נבחרות"
const onlyInPicks = (job) => Boolean(job.is_discovery) && verdictOf(job) !== 'yes';

export const isInFeed = (job) => Boolean(job) && job.status === 'COMPLETED' && !job.is_archived && undecided(job) && !onlyInPicks(job);

// למה משרה שהושלמה לא בפיד: תווית קצרה לשורה בריצה. null = בפיד, או שעוד לא הושלמה
export const feedExclusion = (job) => {
  if (!job || job.status !== 'COMPLETED' || isInFeed(job)) return null;
  const s = job.application_status;
  if (job.user_action === 'stale') return { kind: 'stale', label: 'ירדה מהפיד' };
  if (job.user_action === 'applied' || PIPELINE_STAGES.includes(s)) return { kind: 'applied', label: 'כבר הגשת' };
  if (s === 'not_relevant' || (job.user_action === 'ignored' && !STATUS_CONFIG[s]?.closed)) {
    return { kind: 'ignored', label: 'סומנה לא רלוונטית' };
  }
  if (STATUS_CONFIG[s]?.closed) return { kind: 'closed', label: `נסגרה: ${STATUS_CONFIG[s].label}` };
  if (!job.is_archived && onlyInPicks(job)) return { kind: 'picks', label: 'בנבחרות' };
  return { kind: 'archived', label: 'בארכיון' };
};

// בריצה: כמה מהמשרות שהושלמו חדשות (בפיד), וכמה כבר טופלו
export const feedRunCounts = (runJobs) => {
  const done = runJobs.filter((j) => j.status === 'COMPLETED');
  const fresh = done.filter(isInFeed).length;
  const onlyPicks = done.filter((j) => feedExclusion(j)?.kind === 'picks').length; // מחכות להחלטה, לא "טופלו"
  return { fresh, handled: done.length - fresh - onlyPicks };
};
