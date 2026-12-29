// משרות נבחרות (T62): מה מוצג, מה נשלח ומה אומרים כשמשהו לא עובד. החוזה: docs/handoff/T61.md.
// לוגיקה טהורה בלי React - נבדקת ב-tests/js/discovery.test.mjs (מורץ מ-pytest).
import { PIPELINE_STATUS_LABELS, isFailed, isProcessing } from '../constants/jobStatus.js';
import { applicationLabel, isApplication } from './applications.js';
import { careerFacts, careerStep } from './careerFacts.js';
import { jobHeading } from './jobView.js';

// --- משרה נבחרת ---

// איפה המשרה עומדת. null = נותחה ומחכה להחלטה, ואז מוצגת ההמלצה
const pickState = (job) => {
  if (!job) return { kind: 'removed', label: 'הוסרה מהרשימה שלך' };
  if (isApplication(job)) return { kind: 'applied', label: applicationLabel(job) };
  if (job.application_status === 'not_relevant') return { kind: 'closed', label: 'סימנת "לא רלוונטי"' };
  if (job.is_archived) return { kind: 'closed', label: 'בארכיון' };
  if (isProcessing(job.status)) return { kind: 'processing', label: PIPELINE_STATUS_LABELS[job.status] };
  if (isFailed(job.status)) return { kind: 'failed', label: PIPELINE_STATUS_LABELS[job.status] };
  return null;
};

// pick מהשרת + השורה של אותה משרה ברשימה שבמסך (jobs), שמתעדכנת מיד אחרי פעולה.
// הצעד בקריירה והסיכוי: מהניתוח המלא אם כבר יש כזה (גם כשהצעד "לא ברור"), אחרת מהמיון המהיר.
// כך הכרטיס ודף המשרה אומרים אותו דבר
export const pickView = (pick, jobs = []) => {
  const job = pick.job ? { ...pick.job, ...jobs.find((j) => j.id === pick.job.id) } : null;
  const analyzed = job?.status === 'COMPLETED';
  const facts = analyzed ? careerFacts(job) : null;
  return {
    id: pick.id,
    job,
    title: pick.title,
    company: pick.company,
    location: pick.location,
    url: pick.url,
    foundAt: pick.decided_at || pick.first_seen_at,
    step: careerStep(analyzed && job.career_step ? job.career_step : pick.career_step),
    chance: (analyzed ? job.acceptance_probability : null) ?? pick.chance,
    interest: pick.interest,
    reason: job ? pick.reason : null, // משרה שהוסרה: רק השורה שאומרת את זה
    analyzed,
    salary: facts?.salary || null,
    conditions: facts?.conditions || [],
    state: pickState(job),
    approved: Boolean(job) && !isApplication(job) && Boolean(job.agent_apply_approved ?? pick.agent_apply_approved),
  };
};

export const PICK_FILTERS = [
  { id: 'all', label: 'הכל' },
  { id: 'upgrade', label: 'שדרוג' },
  { id: 'parallel', label: 'מקבילות' },
];
export const matchesPickFilter = (view, filter) => filter === 'all' || view.step?.key === filter;

// כמה נבחרות מחכות להחלטה (התג בתפריט). מתוך רשימת המשרות, בלי קריאה נוספת לשרת
export const isOpenPick = (job) => Boolean(job?.is_discovery) && job.status === 'COMPLETED' && !job.is_archived
  && !isApplication(job) && (!job.application_status || job.application_status === 'pending');

// השורות של המסך, ומשרות שהוסרו מהרשימה בסוף. משרה שעוד מחכה להחלטה ואין לה pick (החברה הוסרה מהמעקב, או שנבחרה לפני יותר מ-30 יום)
// נשארת כאן: היא לא בפיד כשההמלצה "לא להגיש", ובלי זה היא לא הייתה בשום מקום
export const pickViews = (picks, jobs = []) => {
  const known = new Set(picks.map((p) => p.job?.id));
  const rest = jobs.filter((j) => isOpenPick(j) && !known.has(j.id)).map((j) => {
    const { title, sub } = jobHeading(j);
    return pickView({ id: `job-${j.id}`, title, company: sub, url: j.url, first_seen_at: j.created_at, chance: j.acceptance_probability, job: j }, jobs);
  });
  const views = [...picks.map((p) => pickView(p, jobs)), ...rest];
  const removed = (v) => v.state?.kind === 'removed';
  return [...views.filter((v) => !removed(v)), ...views.filter(removed)];
};

// --- למה לא נבחרה ---
const SKIP_TEXT = {
  blocker: 'יש דרישה שחוסמת אותך',
  low_chance: 'סיכוי נמוך לראיון',
  low_interest: 'פחות מתאימה למה שמעניין אותך',
  duplicate: 'כבר נמצאת אצלך',
  over_limit: 'היו מתאימות ממנה. היא תתחרה שוב בחיפוש הבא',
  unranked: 'עוד לא דורגה. תיבדק שוב בחיפוש הבא',
};
// ההסבר של ה-AI מתווסף רק כשהוא מוסיף משהו על הסיבה
export const skipView = (pick) => ({
  why: SKIP_TEXT[pick.skip_reason] || 'לא נבחרה',
  detail: ['blocker', 'low_chance', 'low_interest'].includes(pick.skip_reason) ? pick.reason || null : null,
});

// --- כיוונים, מילים ואזורים ---
export const ROLE_TIERS = {
  core: { label: 'הכיוון שלך', hint: 'קרוב למה שעשית' },
  adjacent: { label: 'תחום קרוב', hint: 'רוב הניסיון עובר' },
  stretch: { label: 'קפיצה', hint: 'יש פער להשלים' },
};

export const MAX_TERMS = 30; // כמו ב-src/models/discovery_models.py
export const MAX_TERM_CHARS = 60;
export const MAX_LOCATIONS = 20;
export const MAX_DAILY = 10;

// "CSM, Customer Success" -> שני ביטויים. בלי ריקים וכפולים (גם ברישיות שונה), עד המגבלה של השרת
export const addTerms = (list, text, max = MAX_TERMS) => {
  const out = [...list];
  for (const raw of String(text).split(/[,\n;]/)) {
    const term = raw.replace(/\s+/g, ' ').trim().slice(0, MAX_TERM_CHARS).trim();
    if (term && out.length < max && !out.some((t) => t.toLowerCase() === term.toLowerCase())) out.push(term);
  }
  return out;
};

// השרת מכיר את שמות האזורים ומתרגם אותם לערים (T60)
export const WHOLE_COUNTRY = 'ישראל';
export const REGIONS = [
  { value: WHOLE_COUNTRY, label: 'כל הארץ' },
  ...['מרכז', 'שרון', 'שפלה', 'ירושלים', 'צפון', 'דרום'].map((value) => ({ value, label: value })),
];
const isRegion = (place) => REGIONS.some((r) => r.value === place);
export const customPlaces = (locations) => locations.filter((l) => !isRegion(l));

// רשימה ריקה בשרת = בלי הגבלה, כולל חו"ל. לכן כשלא נשאר כלום חוזרים ל"כל הארץ"
const orWholeCountry = (list) => (list.length ? list : [WHOLE_COUNTRY]);

export const toggleRegion = (locations, value) => {
  if (value === WHOLE_COUNTRY) return [WHOLE_COUNTRY, ...customPlaces(locations)];
  if (locations.includes(value)) return orWholeCountry(locations.filter((l) => l !== value));
  return [...locations.filter((l) => l !== WHOLE_COUNTRY), value];
};
// עיר לצד "כל הארץ" לא משנה כלום, ולכן היא מחליפה אותו
export const addPlace = (locations, text) => addTerms(locations.filter((l) => l !== WHOLE_COUNTRY), text, MAX_LOCATIONS);
export const removePlace = (locations, place) => orWholeCountry(locations.filter((l) => l !== place));

// --- מצב החיפוש ---

// הגדרות שהשתנו (גם לפני תשובת השרת): settings, והבחירה בכיווני התפקיד
export const withSettings = (overview, changes) => {
  if (!overview) return overview;
  const settings = { ...overview.settings, ...changes };
  return { ...overview, settings, roles: overview.roles.map((r) => ({ ...r, selected: settings.roles.includes(r.title) })) };
};

// מה חסר כדי לחפש, בלי קשר להפעלה. אותם כללים כמו blocked_by בשרת
export const missingForRun = ({ settings, companies }) => {
  if (!settings.include.length && !settings.roles.length) return 'no_terms';
  return companies.some((c) => c.active) ? null : 'no_companies';
};

// הפעלה ראשונה: עוד לא היה חיפוש, והשרת אומר שמשהו חסר (או כבוי)
export const needsSetup = (overview) => Boolean(overview) && !overview.last_run && !overview.running && overview.blocked_by !== null;

const timeFmt = new Intl.DateTimeFormat('he-IL', { hour: '2-digit', minute: '2-digit', hour12: false });
const dayFmt = new Intl.DateTimeFormat('he-IL', { day: 'numeric', month: 'short' });
const dayStart = (t) => { const d = new Date(t); d.setHours(0, 0, 0, 0); return d.getTime(); };

// "היום ב-14:03" / "מחר ב-09:51" / "2 בינו׳ ב-08:00". null כשאין זמן
export const clockText = (iso, now = Date.now()) => {
  const t = Date.parse(iso || '');
  if (Number.isNaN(t)) return null;
  const days = Math.round((dayStart(t) - dayStart(now)) / 86_400_000);
  const day = days === 0 ? 'היום' : days === 1 ? 'מחר' : days === -1 ? 'אתמול' : dayFmt.format(t);
  return `${day} ב-${timeFmt.format(t)}`;
};

// הסריקה רצה בתוך השרת, והוא נרדם כשאין שימוש: השעה היא המוקדמת ביותר
export const nextRunText = (iso, now = Date.now()) => {
  if (!iso) return null;
  return Date.parse(iso) <= now ? 'החיפוש הבא יתחיל בקרוב' : `החיפוש הבא: ${clockText(iso, now)}`;
};

const plural = (n, one, many) => (n === 1 ? one : `${n} ${many}`);

export const BLOCKED_TEXT = {
  disabled: 'החיפוש האוטומטי כבוי.',
  no_terms: 'אין מה לחפש: צריך לבחור כיוון תפקיד או לכתוב מילה לחיפוש.',
  no_companies: 'אין חברות פעילות במעקב.',
};

// מה קרה בחיפוש האחרון: { text, tone }. note של השרת הוא מידע, לא תקלה
export const lastRunView = (run, running) => {
  if (!run) return { text: running ? 'החיפוש הראשון מתחיל.' : 'עוד לא היה חיפוש.', tone: 'info' };
  const read = plural(run.scanned, 'נקראה משרה אחת', 'משרות נקראו');
  const chosen = run.selected ? plural(run.selected, 'אחת נבחרה', 'נבחרו') : 'לא נבחרה משרה חדשה';
  if (running) return { text: run.finished_at ? 'החיפוש מתחיל.' : `${read} עד עכשיו.`, tone: 'info' };
  if (run.error) return { text: run.error, tone: 'danger' };
  if (!run.finished_at) return { text: 'החיפוש האחרון נקטע באמצע, כנראה כי השרת נרדם.', tone: 'warn' };
  return { text: `${read}, ${chosen}.${run.note ? ` ${run.note}` : ''}`, tone: 'info' };
};

// הוספה של כמה חברות, אחת אחרי השנייה
export const progressText = ({ done, total }) => `מוסיף ${Math.min(done + 1, total)} מתוך ${total}…`;

// --- שגיאות ---
// detail הוא משפט בעברית להצגה. ב-429 הוא { message, retry_at }, ובאימות של שדה (422) הוא רשימה
export const discoveryError = (error, fallback = 'הפעולה נכשלה. אפשר לנסות שוב.') => {
  const status = error?.response?.status ?? null;
  const detail = error?.response?.data?.detail;
  if (status === null) return { status, message: 'אין חיבור לשרת. אפשר לנסות שוב.', retryAt: null };
  if (status === 501) return { status, message: 'החלק הזה עוד לא זמין בשרת. הוא יופעל בגרסה הבאה.', retryAt: null };
  if (detail && typeof detail === 'object' && !Array.isArray(detail)) {
    return { status, message: detail.message || fallback, retryAt: detail.retry_at || null };
  }
  if (Array.isArray(detail)) return { status, message: 'הערך לא מתאים. כדאי לקצר או לתקן אותו ולנסות שוב.', retryAt: null };
  return { status, message: typeof detail === 'string' && /[א-ת]/.test(detail) ? detail : fallback, retryAt: null };
};
export const errorText = (error, now = Date.now()) => (
  error.retryAt ? `${error.message} אפשר שוב ${clockText(error.retryAt, now)}.` : error.message
);
