// הגשות (T59): מה היא הגשה, איפה היא מוצגת, ומה מותר לעשות בה. כלל אחד לכל הדשבורד: רשימת ההגשות,
// הארכיון, המונים, דף המשרה ו"סריקה מחדש".
// לוגיקה טהורה בלי React - נבדקת ב-tests/js/applications.test.mjs (מורץ מ-pytest).
import { APPLICATION_STATUSES, PIPELINE_STAGES, getStatusLabel } from '../constants/statusConfig.js';
import { isStaleApplication, relativeTime } from './jobView.js';
import { sortByClosed } from './screenView.js';

// הגשה = אחד מחמשת הסטטוסים, או applied_at מלא: הוגשה ואז סומנה "לא רלוונטי" ("ויתרת"). אלה בדיוק
// המשרות שהשרת לא מוחק בניקוי הארכיון (T58). חזרה ל-pending ("ביטול" אחרי "הגשתי") מאפסת את applied_at
export const isApplication = (job) =>
  Boolean(job) && (APPLICATION_STATUSES.includes(job.application_status) || Boolean(job.applied_at));

// פתוחה = עוד בתהליך, גם אם הורדה מהלוח. זה המספר בתפריט, בכותרת, בסקירה ובסינון "פתוחות"
export const isOpen = (job) => isApplication(job) && PIPELINE_STAGES.includes(job.application_status);

// הלוח: הגשות פתוחות. is_archived בהגשה = "הורדה מהלוח" (השלב נשמר), והיא נשארת ברשימה
export const isOnBoard = (job) => isOpen(job) && !job.is_archived;
export const isOffBoard = (job) => isOpen(job) && Boolean(job.is_archived);

// מסך הארכיון: מה שירד מהשולחן בלי שהוגש
export const isInArchive = (job) => Boolean(job?.is_archived) && !isApplication(job);

// --- סינון לפי תוצאה ---
// "בשיחה או בראיון" הוא המצב עכשיו: הרשימה מהשרת לא אומרת לאן הגיעה הגשה שכבר נסגרה
export const OUTCOMES = [
  { id: 'open', label: 'פתוחות' },
  { id: 'all', label: 'הכל' },
  { id: 'in_talks', label: 'בשיחה או בראיון' },
  { id: 'rejected', label: 'נדחו' },
  { id: 'ghosted', label: 'ללא מענה' },
  { id: 'withdrawn', label: 'ויתרת' },
];

// open / rejected / ghosted / withdrawn: כל הגשה באחת מהן בדיוק
export const matchesOutcome = (job, outcome) => {
  if (outcome === 'all') return true;
  if (outcome === 'open') return isOpen(job);
  if (outcome === 'in_talks') return isOpen(job) && job.application_status !== 'applied';
  if (outcome === 'withdrawn') return !APPLICATION_STATUSES.includes(job.application_status);
  return job.application_status === outcome;
};

// כמה בכל סינון. הקבוצות הבלעדיות מסתכמות תמיד ל"הכל"
export const outcomeCounts = (jobs) => Object.fromEntries(OUTCOMES.map((o) => [o.id, jobs.filter((j) => matchesOutcome(j, o.id)).length]));

const submittedTime = (job) => Date.parse(job.applied_at || job.updated_at) || 0;

// מה שנסגר: לפי זמן הסגירה (דחייה מהבוקר ראשונה). השאר: לפי זמן ההגשה
export const sortApplications = (jobs, outcome) => (
  ['rejected', 'ghosted', 'withdrawn'].includes(outcome)
    ? sortByClosed(jobs)
    : [...jobs].sort((a, b) => submittedTime(b) - submittedTime(a))
);

export const staleApplications = (jobs, now = Date.now()) => jobs.filter((j) => isOnBoard(j) && isStaleApplication(j, now));

// --- טקסט ---
export const applicationLabel = (job) => (
  isApplication(job) && matchesOutcome(job, 'withdrawn') ? 'ויתרת' : getStatusLabel(job.application_status || 'pending')
);

// השורה מתחת לשם: התוצאה · מתי · מתי הוגש. ב"הוגש" שני הזמנים הם אותו זמן, ומופיע אחד
export const applicationMeta = (job, now = Date.now()) => {
  const submitted = relativeTime(job.applied_at, now);
  const waiting = job.application_status === 'applied';
  return [
    applicationLabel(job),
    waiting ? submitted || relativeTime(job.updated_at, now) : relativeTime(job.updated_at, now),
    !waiting && submitted && `הוגש ${submitted}`,
  ].filter(Boolean);
};

// --- ציר הזמן בדף המשרה ---
const WHO = { user: 'אתה', agent: 'הסוכן', auto: 'אוטומטי' };

// events: מ-GET /api/jobs/{id}, מהישן לחדש. backfill = נרשם לפני שהייתה היסטוריה: הזמן משוער, ומי עדכן לא ידוע
export const timelineItems = (events, now = Date.now()) => {
  let submitted = false; // "לא רלוונטי" אחרי הגשה הוא "ויתרת"
  return (events || []).map((e, i) => {
    let label = getStatusLabel(e.to_status);
    if (e.to_status === 'pending') label = 'חזרה לבדיקה';
    else if (e.to_status === 'not_relevant' && submitted) label = 'ויתרת';
    submitted = e.to_status !== 'pending' && (submitted || APPLICATION_STATUSES.includes(e.to_status));
    return {
      key: `${i}:${e.to_status}`,
      status: e.to_status,
      label,
      when: relativeTime(e.created_at, now),
      iso: e.created_at,
      who: WHO[e.source] || null,
      estimated: e.source === 'backfill',
    };
  });
};

// --- "סריקה מחדש" של קישור שכבר קיים ---
// היא מחיקה ואז הוספה (rescanJob ב-apiErrors.js), ולכן מוחקת גם הגשה עם כל ההיסטוריה שלה.
// link: { id, url } מתשובת השרת (ב-409 אין id). השרת מוחק כל שורה שה-url או ה-source_url שלה הוא הקישור,
// ולכן מספיק שאחת מהן הוגשה.
// applied = לא מציעים, מובילים לדף המשרה · rescan = אפשר · unknown = לא ברשימה שנטענה: רק באישור מפורש
export const rescanPlan = (jobs, { id, url }) => {
  const same = jobs.filter((j) => (id !== null && id !== undefined && j.id === id) || (url && (j.url === url || j.source_url === url)));
  const applied = same.find(isApplication);
  if (applied) return { kind: 'applied', job: applied };
  return same.length ? { kind: 'rescan', job: same[0] } : { kind: 'unknown', job: null };
};
