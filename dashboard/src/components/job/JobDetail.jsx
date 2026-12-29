import React, { useState } from 'react';
import {
  AlertCircle, Ban, Check, ChevronDown, Copy, ExternalLink, Loader2, MoreHorizontal, RefreshCw, RotateCcw,
  Send, Sparkles, Trash2, TrendingUp, X,
} from 'lucide-react';
import Button from '../ui/Button';
import { HeroScore, VerdictBadge } from '../ui/Score';
import { Menu, MenuItem } from '../ui/Feedback';
import { MetaLine } from '../ui/Meta';
import { useToast } from '../../hooks/useToast';
import { useConfirm } from '../../hooks/useConfirm';
import { useJobDetails } from '../../hooks/useJobDetails';
import { PIPELINE_STEPS, stepStates } from '../../utils/pipeline';
import ApplicationStepper from './ApplicationStatus';
import AgentNote from './AgentNote';
import AgentApproval from './AgentApproval';
import AgentReason from './AgentReason';
import ApplicationTimeline from './ApplicationTimeline';
import CareerFacts from './CareerFacts';
import {
  FAILED_STATUS_LABELS, isFailed, isProcessing, needsManualContent,
} from '../../constants/jobStatus';
import {
  blockersOf, decisionPrimary, gapsOf, isManualJob, jobHeading, jobHost, relativeTime, verdictOf,
} from '../../utils/jobView';
import { mergeJobDetails } from '../../utils/jobDetails';
import { isApplication } from '../../utils/applications';

// --- חלקים ---

// מטא: חברה · "נוסף לפני 3 ימים" · האתר. כל פריט מבודד (MetaLine), בלי נקודה יתומה בתחילת שורה (T31a)
const Header = ({ job }) => {
  const { title, sub, titleIsUrl } = jobHeading(job);
  const host = jobHost(job);
  const added = relativeTime(job.created_at);
  const site = host && job.url?.startsWith('http') && (
    <a href={job.url} target="_blank" rel="noopener noreferrer" className="text-accent hover:underline inline-flex items-center gap-1 touch:min-h-11 align-middle" dir="ltr">
      {host}<ExternalLink size={12} aria-hidden />
    </a>
  );
  return (
    <div className="flex flex-col gap-1.5">
      <div className="text-[13px] text-ink-2">
        <MetaLine wrap items={[sub, added && `נוסף ${added}`, site]} />
      </div>
      <h2 className={`font-bold leading-tight tracking-[-0.015em] ${titleIsUrl ? 'font-mono text-lg font-normal break-all' : 'text-[26px] max-sm:text-[22px]'}`} dir="auto">
        {title}
      </h2>
    </div>
  );
};

const VerdictBlock = ({ job }) => {
  const blockers = blockersOf(job).length;
  const gaps = gapsOf(job).length;
  const p = job.acceptance_probability;
  return (
    <div className="grid grid-cols-[1.3fr_1fr_1fr] max-md:grid-cols-2 rounded-lg shadow-[0_0_0_1px_var(--line)] overflow-hidden">
      <div className="p-5 max-sm:p-4 max-md:col-span-2 max-md:border-b border-line"><HeroScore score={job.suitability_score} /></div>
      <div className="p-5 max-sm:p-4 flex flex-col gap-2 md:border-s border-line">
        <span className="text-xs font-semibold text-ink-2">סיכוי לראיון</span>
        <span className="flex items-baseline gap-0.5">
          <span className="num text-[32px] max-sm:text-[28px] font-semibold leading-none">{p ?? '—'}</span>
          {p !== null && p !== undefined && <span className="text-ink-3">%</span>}
        </span>
        <span className="text-xs text-ink-2">הערכת ה-AI</span>
      </div>
      <div className="p-5 max-sm:p-4 flex flex-col gap-2 border-s border-line bg-sunken/70">
        <span className="text-xs font-semibold text-ink-2">המלצה</span>
        <VerdictBadge job={job} size="lg" />
        <span className="text-xs text-ink-2">
          {blockers ? `${blockers} ${blockers === 1 ? 'חוסם' : 'חוסמים'}` : 'אין חוסמים'}
          {gaps ? ` · ${gaps} ${gaps === 1 ? 'פער' : 'פערים'}` : ''}
        </span>
      </div>
    </div>
  );
};

const Blockers = ({ job }) => {
  const items = blockersOf(job);
  if (!items.length) {
    return (
      <p className="flex items-center gap-2 text-sm text-go font-medium">
        <Check size={16} strokeWidth={2.6} aria-hidden /> ה-AI לא מצא חוסמים במשרה הזו
      </p>
    );
  }
  return (
    <section aria-labelledby="blockers-h" className="flex flex-col gap-2.5">
      <h3 id="blockers-h" className="text-[15px] font-bold flex items-center gap-2"><Ban size={16} className="text-danger" aria-hidden />חוסמים</h3>
      <ol className="flex flex-col gap-1.5">
        {items.map((b, i) => (
          <li key={i} className="flex gap-3 px-3.5 py-3 rounded-[10px] bg-danger-soft leading-relaxed">
            <span className="num font-bold text-danger">{i + 1}</span>
            <span dir="auto">{b}</span>
          </li>
        ))}
      </ol>
    </section>
  );
};

const Gaps = ({ job }) => {
  const items = gapsOf(job);
  if (!items.length) return null;
  return (
    <section aria-labelledby="gaps-h" className="flex flex-col gap-2.5">
      <h3 id="gaps-h" className="text-[15px] font-bold flex items-center gap-2"><TrendingUp size={16} className="text-warn" aria-hidden />פערי ידע</h3>
      <ul className="flex flex-col gap-1.5 ps-5 list-disc marker:text-ink-3 text-ink leading-relaxed">
        {/* הכיוון על התוכן ולא על ה-li: פער באנגלית ("Go") קיבל li משמאל-לימין, והתבליט שלו ברח לקצה השמאלי של המסך */}
        {items.map((g, i) => <li key={i}><span dir="auto">{g}</span></li>)}
      </ul>
    </section>
  );
};

const Reading = ({ title, children, id }) => (
  <section aria-labelledby={id} className="flex flex-col gap-2">
    <h3 id={id} className="text-[15px] font-bold">{title}</h3>
    <div className="text-base leading-[1.75] text-ink max-w-[68ch] whitespace-pre-line" dir="auto">{children}</div>
  </section>
);

const FullDescription = ({ text }) => {
  const [open, setOpen] = useState(false);
  if (!text) return null;
  return (
    <section className="border-t border-line pt-5">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="inline-flex items-center gap-1.5 text-sm font-semibold text-ink-2 hover:text-ink touch:min-h-11"
      >
        <ChevronDown size={16} className={`transition-transform ${open ? 'rotate-180' : ''}`} aria-hidden />
        {open ? 'הסתרת תיאור המשרה המקורי' : 'תיאור המשרה המקורי'}
      </button>
      {open && (
        <div className="state-fade mt-3 p-4 rounded-md bg-sunken text-[13px] leading-relaxed text-ink-2 whitespace-pre-wrap max-h-[50vh] scroll-area" dir="auto">
          {text}
        </div>
      )}
    </section>
  );
};

// פרטי המשרה (תיאור, הסבר ה-AI, סיכום) נטענים לפי id כשפותחים משרה (T13): /results בלעדיהם
const DetailsLoading = () => (
  <p role="status" className="flex items-center gap-2 text-sm text-ink-3">
    <Loader2 size={16} className="animate-spin" aria-hidden />טוען את פרטי המשרה…
  </p>
);

const DetailsError = ({ onRetry }) => (
  <div role="alert" className="flex flex-wrap items-center gap-3 text-sm text-ink-2">
    <span className="flex items-center gap-2"><AlertCircle size={16} className="text-danger" aria-hidden />לא הצלחתי לטעון את פרטי המשרה.</span>
    <Button size="sm" variant="secondary" onClick={onRetry}><RefreshCw size={14} aria-hidden />נסה שוב</Button>
  </div>
);

const JobGone = () => (
  <div role="alert" className="flex gap-2.5 px-4 py-3 rounded-[10px] bg-danger-soft text-sm">
    <AlertCircle size={18} className="text-danger shrink-0 mt-0.5" aria-hidden />
    <span>המשרה כבר לא קיימת (אולי נמחקה ממקום אחר). היא תרד מהרשימה בעדכון הבא.</span>
  </div>
);

// ההסבר, הסיכום והתיאור המלא: מהפרטים שנטענו. בטעינה חוזרת (השורה השתנתה) הקודמים נשארים
const AnalysisTexts = ({ job, status, onRetry }) => {
  if (status === 'loading') return <DetailsLoading />;
  return (
    <>
      {status === 'error' && <DetailsError onRetry={onRetry} />}
      {job.formatted_message && <Reading id="why-h" title="ההסבר של ה-AI">{job.formatted_message}</Reading>}
      {job.job_summary_hebrew && <Reading id="sum-h" title="על המשרה">{job.job_summary_hebrew}</Reading>}
      <FullDescription text={job.full_description} />
    </>
  );
};

// משרה שעוד בצינור: איפה היא עומדת, ומקום שמור לציון
const ProcessingState = ({ job }) => {
  const states = stepStates(job.status);
  return (
    <div className="flex flex-col gap-5">
      <ol className="flex flex-col">
        {PIPELINE_STEPS.map((step, i) => {
          const s = states[i];
          return (
            <li key={step.key} className={`flex items-center gap-3 h-10 ${s === 'working' || s === 'waiting' ? 'text-accent font-semibold' : s === 'off' ? 'text-ink-3' : ''}`}>
              <span className={`size-5 rounded-full inline-flex items-center justify-center shrink-0 ${s === 'done' ? 'bg-go-fill text-ink-inverse' : s === 'off' ? 'bg-sunken' : 'bg-accent-soft'}`}>
                {s === 'done' && <Check size={12} strokeWidth={3.2} aria-hidden />}
                {s === 'working' && <span className="size-2 rounded-full bg-accent pulse-dot" />}
                {s === 'waiting' && <span className="size-2 rounded-full border-2 border-accent box-border" />}
              </span>
              <span className="flex-1">{step.label}</span>
              <span className="text-xs">{s === 'done' ? 'הושלם' : s === 'working' ? 'עכשיו' : s === 'waiting' ? 'בתור' : ''}</span>
            </li>
          );
        })}
      </ol>
      <div className="rounded-lg bg-sunken h-24 flex items-center justify-center text-[13px] text-ink-3">
        הציון, ההמלצה והחוסמים יופיעו כאן כשהניתוח יסתיים
      </div>
    </div>
  );
};

// משרה שנכשלה: מה קרה, ותיקון במקום (הדבקת תוכן / ניסיון חוזר)
// descLoading: התיאור עוד נטען. הטופס מוצג רק אחריו, כדי שימולא מראש בתיאור שנסרק.
// descError: הטעינה נכשלה. הטופס מוצג ריק (אפשר להדביק), עם הודעה וניסיון חוזר לטעינה (onRetryDesc).
const FailedState = ({ job, onAction, onRetry, descLoading = false, descError = false, onRetryDesc }) => {
  const manual = needsManualContent(job.status);
  const [title, setTitle] = useState(job.job_title && job.job_title !== 'Unknown' ? job.job_title : '');
  const [company, setCompany] = useState(job.company && !/^https?:/.test(job.company) && job.company !== 'Unknown' ? job.company : '');
  const [desc, setDesc] = useState(job.full_description || '');
  const [busy, setBusy] = useState(null);
  const canSave = title.trim() && company.trim() && desc.trim();

  const save = async () => {
    setBusy('save');
    await onAction(job, 'manual_update', { title: title.trim(), company: company.trim(), description: desc });
    setBusy(null);
  };
  const retry = async () => {
    setBusy('retry');
    await onRetry(job.url);
    setBusy(null);
  };

  const fieldCls = 'w-full rounded-md border border-line-strong bg-surface px-3 py-2.5 focus:outline-2 focus:outline-accent focus:outline-offset-1';
  return (
    <div className="flex flex-col gap-4 max-md:pb-[calc(var(--safe-bottom)+1.5rem)]">
      <div role="alert" className="flex gap-2.5 px-4 py-3 rounded-[10px] bg-danger-soft">
        <AlertCircle size={18} className="text-danger shrink-0 mt-0.5" aria-hidden />
        <div className="flex flex-col gap-1 text-sm">
          <strong className="text-danger font-semibold">{FAILED_STATUS_LABELS[job.status] || 'העיבוד נכשל'}</strong>
          {job.error_log && <span className="text-ink-2 break-words" dir="auto">{job.error_log}</span>}
          {manual && <span className="text-ink">אם יש לך את טקסט המשרה, הדבק אותו כאן והניתוח ירוץ ישירות.</span>}
        </div>
      </div>
      {manual && descLoading && <DetailsLoading />}
      {manual && descError && <DetailsError onRetry={onRetryDesc} />}
      {manual && !descLoading && (
        <div className="flex flex-col gap-3">
          <div className="grid grid-cols-2 max-sm:grid-cols-1 gap-3">
            <label className="flex flex-col gap-1.5 text-xs font-semibold text-ink-2">כותרת המשרה
              <input value={title} onChange={(e) => setTitle(e.target.value)} className={`${fieldCls} text-sm font-normal text-ink`} dir="auto" />
            </label>
            <label className="flex flex-col gap-1.5 text-xs font-semibold text-ink-2">חברה
              <input value={company} onChange={(e) => setCompany(e.target.value)} className={`${fieldCls} text-sm font-normal text-ink`} dir="auto" />
            </label>
          </div>
          <label className="flex flex-col gap-1.5 text-xs font-semibold text-ink-2">תוכן המשרה
            <textarea
              value={desc}
              onChange={(e) => setDesc(e.target.value)}
              rows={10}
              placeholder="הדבקת תיאור המשרה…"
              className={`${fieldCls} text-sm font-normal text-ink leading-relaxed resize-y min-h-48`}
              dir="auto"
            />
          </label>
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        {manual && !descLoading && (
          <Button variant="primary" onClick={save} disabled={!canSave || busy}>
            {busy === 'save' ? <Loader2 size={16} className="animate-spin" aria-hidden /> : <Sparkles size={16} aria-hidden />}
            שמירה וניתוח
          </Button>
        )}
        {/* "נסה שוב" הראשי עבר לפס הפעולות (T33). בגוף נשאר רק כשהדבקת הטקסט היא הראשית.
            לא בזמן טעינת התיאור: בסופה הרכיב נטען מחדש (key), ולחיצה שנייה הייתה אפשרית */}
        {manual && !isManualJob(job) && (
          <Button variant="secondary" onClick={retry} disabled={Boolean(busy) || descLoading}>
            {busy === 'retry' ? <Loader2 size={16} className="animate-spin" aria-hidden /> : <RefreshCw size={16} aria-hidden />}
            נסה שוב
          </Button>
        )}
      </div>
      {manual && !canSave && desc.trim() && <p className="text-xs text-ink-3">צריך כותרת, חברה ותוכן כדי לשלוח לניתוח.</p>}
    </div>
  );
};

// --- הפרט כולו ---
// context: review (החלטה) / applied (מעקב) / archive (החזרה לבדיקה)
// onAgentApproval(job, approved): אישור לסוכן להגיש למשרה שהמערכת מצאה (T62)
// onUndo(job): ביטול "הגשתי" / "לא רלוונטי" מתוך ההודעה (T31a). בלעדיו ההודעה בלי "ביטול"
const JobDetail = ({ job, context = 'review', onAction, onDelete, onUpdateStatus, onRetry, onDecided, onUndo, onAgentApproval, layout = 'pane' }) => {
  const toast = useToast();
  const [confirm, confirmEl] = useConfirm();
  const [busy, setBusy] = useState(null);
  // התיאור והטקסטים של ה-AI לא ב-/results: נטענים כאן לפי id. view = הרשימה + הפרטים
  const { status: detailsStatus, details, retry: retryDetails } = useJobDetails(job);
  const view = mergeJobDetails(job, details);
  const gone = detailsStatus === 'gone';
  const processing = isProcessing(job.status);
  const failed = isFailed(job.status);
  const completed = !processing && !failed;
  const pending = !job.application_status || job.application_status === 'pending';
  const submitted = isApplication(job);
  const manual = isManualJob(job);
  const external = job.url?.startsWith('http');

  const decide = async (status) => {
    setBusy(status);
    const ok = await onUpdateStatus(job.url, status);
    setBusy(null);
    if (ok) {
      // לחיצה לא מכוונת באגודל: 5 שניות לבטל (חזרה ל-pending דרך action 'none', בלי שינוי בשרת)
      const undo = onUndo ? { label: 'ביטול', onAction: () => onUndo(job) } : null;
      toast(status === 'applied' ? 'סומן כהוגש · עבר להגשות' : 'סומן כלא רלוונטי · עבר לארכיון', 'neutral', undo);
      onDecided?.(job);
    }
  };

  const reanalyze = async () => {
    setBusy('retry');
    await onRetry(job.url);
    setBusy(null);
  };

  const copyLink = async () => {
    try {
      await navigator.clipboard.writeText(job.url);
      toast('הקישור הועתק');
    } catch {
      toast('לא הצלחתי להעתיק את הקישור', 'danger');
    }
  };

  const remove = async () => {
    const ok = await confirm({
      title: 'למחוק את המשרה?',
      body: submitted
        ? 'זו משרה שהגשת אליה. גם ההגשה וההיסטוריה שלה יימחקו לצמיתות, והיא לא תיספר בסיכום. אי אפשר לבטל.'
        : 'המשרה והניתוח שלה יימחקו לצמיתות. אי אפשר לבטל.',
      confirmLabel: 'מחיקה',
      danger: true,
    });
    if (!ok) return;
    const done = await onDelete?.(job);
    if (done) onDecided?.(job);
  };

  // ההיסטוריה של ההגשה (T59) מגיעה עם הפרטים. בהגשה תמיד יש אירוע: בזמן הטעינה נשמר לו מקום
  const timeline = detailsStatus === 'loading' && submitted
    ? <div className="skeleton h-5 w-52" aria-hidden />
    : <ApplicationTimeline events={view.events} />;

  const verdict = verdictOf(job);
  const deciding = completed && pending;
  const showStepper = completed && context !== 'review' && !pending;
  // T33: משרה שנכשלה וניתנת לניסיון חוזר - "נסה שוב" הוא הפעולה הראשית בפס. כשצריך הדבקת טקסט, ההדבקה ראשית ואין כאן כפתור
  const retryable = failed && !gone && !needsManualContent(job.status) && !manual;
  const secondaryStacked = deciding || retryable;
  const primary = decisionPrimary(job);
  // הבולט: "הגשתי" ירוק מלא / "לא רלוונטי" כהה מלא. בלי בולט (התאמה חלקית בלי המלצה): "הגשתי" ירוק רך
  const decisionVariant = (status) => {
    if (primary === status) return status === 'applied' ? 'goSolid' : 'primary';
    return status === 'applied' && primary === null ? 'go' : 'secondary';
  };
  const decisionCls = 'max-sm:flex-1 max-sm:px-2 justify-center sm:min-w-32'; // ריפוד צר בנייד: כל הפס בשורה אחת גם ב-360px
  // משני בנייד: אייקון מעל תווית קצרה, ברוחב קבוע, כדי שלשני כפתורי ההחלטה יישאר רוב הפס
  const stackedCls = 'max-sm:flex-col max-sm:gap-0.5 max-sm:w-14 max-sm:px-0 max-sm:text-xs';

  return (
    <div className={`flex flex-col min-h-0 ${layout === 'pane' ? 'h-full' : ''}`}>
      {confirmEl}
      {/* swap-in (T36): אחרי החלטה עוברים למשרה הבאה (JobDetail מקבל key חדש), והתוכן נכנס ברכות.
          פס הפעולות לא זז, כדי שהאגודל יישאר במקום */}
      <div className={`swap-in flex-1 min-h-0 flex flex-col gap-6 [&>*]:shrink-0 ${layout === 'pane' ? 'scroll-area px-9 max-xl:px-7 py-7' : 'px-5 max-sm:px-4 pb-6 pt-1'}`}>
        <Header job={job} />

        {/* למה הסוכן שלח את המשרה (T44): קבוע, גם אחרי "הגשתי" / "לא רלוונטי" */}
        {!gone && <AgentReason job={job} />}

        {/* הערת סוכן (עדכון סטטוס) למשרה שלא נמצאת במעקב הגשה. במעקב היא מוצגת ליד שלב ההגשה למטה */}
        {!gone && !showStepper && <AgentNote job={job} />}

        {gone && <JobGone />}
        {!gone && processing && <ProcessingState job={job} />}
        {!gone && failed && (
          <FailedState
            key={`${job.status}:${detailsStatus === 'loading'}`}
            job={view}
            onAction={onAction}
            onRetry={onRetry}
            descLoading={detailsStatus === 'loading'}
            descError={detailsStatus === 'error'}
            onRetryDesc={retryDetails}
          />
        )}

        {!gone && completed && (
          <>
            {showStepper && (
              <section aria-label="סטטוס ההגשה" className="flex flex-col gap-2">
                <span className="text-xs font-semibold text-ink-2">שלב ההגשה</span>
                <ApplicationStepper job={job} onUpdateStatus={onUpdateStatus} />
                <AgentNote job={job} />
                {timeline}
              </section>
            )}
            <VerdictBlock job={job} />
            {onAgentApproval && <AgentApproval job={job} onApprove={onAgentApproval} />}
            <CareerFacts job={view} />
            <Blockers job={job} />
            <Gaps job={job} />
            <AnalysisTexts job={view} status={detailsStatus} onRetry={retryDetails} />
          </>
        )}
        {/* בלי שלב הגשה למעלה (למשל "הגשתי" שבוטל, או הגשה שחזרה לצינור): ההיסטוריה בסוף */}
        {!gone && !(completed && showStepper) && timeline}
      </div>

      {/* פס הפעולות (T31a): "הגשתי" / "לא רלוונטי" הם הפעולה היומית - ראשונים, ובנייד ברוחב שווה.
          הבולט ביניהם לפי ההמלצה (decisionPrimary); המקום שלהם קבוע, כך שהאגודל לא מחפש.
          "לפתיחת המשרה באתר" ו"עוד" משניים: בנייד אייקון עם תווית קטנה מתחתיו. */}
      <footer className={`shrink-0 border-t border-line bg-surface flex flex-wrap items-center gap-2 ${layout === 'pane' ? 'px-9 max-xl:px-7 py-3.5' : 'px-5 max-sm:px-4 py-3 pb-[max(12px,var(--safe-bottom))] sticky bottom-0'}`}>
        {deciding && (
          <>
            <Button variant={decisionVariant('applied')} onClick={() => decide('applied')} disabled={Boolean(busy)} className={decisionCls}>
              {busy === 'applied' ? <Loader2 size={16} className="animate-spin" aria-hidden /> : <Send size={16} aria-hidden />}
              הגשתי
            </Button>
            <Button variant={decisionVariant('not_relevant')} onClick={() => decide('not_relevant')} disabled={Boolean(busy)} className={decisionCls}>
              {busy === 'not_relevant' ? <Loader2 size={16} className="animate-spin" aria-hidden /> : <X size={16} aria-hidden />}
              לא רלוונטי
            </Button>
          </>
        )}
        {retryable && (
          <Button variant="primary" onClick={reanalyze} disabled={Boolean(busy) || detailsStatus === 'loading'} className={decisionCls}>
            {busy === 'retry' ? <Loader2 size={16} className="animate-spin" aria-hidden /> : <RefreshCw size={16} aria-hidden />}
            נסה שוב
          </Button>
        )}
        {context === 'archive' && (
          <Button variant="secondary" onClick={() => onAction(job, 'none')}>
            <RotateCcw size={16} aria-hidden />החזרה לבדיקה
          </Button>
        )}
        <span className="flex-1 max-sm:hidden" />
        {external && (
          <Button variant="secondary" href={job.url} aria-label="לפתיחת המשרה באתר" className={secondaryStacked ? stackedCls : 'max-sm:px-3'}>
            <ExternalLink size={secondaryStacked ? 16 : 15} aria-hidden />
            <span className="max-sm:hidden">לפתיחת המשרה באתר</span>
            <span className="sm:hidden" aria-hidden>{secondaryStacked ? 'לאתר' : 'לאתר המשרה'}</span>
          </Button>
        )}
        {completed && !manual && (
          <Button
            className="max-sm:hidden"
            variant="secondary"
            size="icon"
            onClick={reanalyze}
            disabled={Boolean(busy)}
            aria-label="ניתוח מחדש"
            title="ניתוח מחדש"
          >
            {busy === 'retry' ? <Loader2 size={16} className="animate-spin" aria-hidden /> : <RefreshCw size={16} aria-hidden />}
          </Button>
        )}
        <Menu
          label="עוד פעולות"
          align="end"
          placement="up"
          className={secondaryStacked ? '' : 'max-sm:ms-auto'} // בקצה השורה גם בלי "לאתר המשרה": אחרת התפריט נחתך
          triggerClassName={`h-10 touch:h-11 inline-flex items-center justify-center gap-1.5 px-3 rounded-md border border-line-strong bg-surface text-sm font-medium text-ink-2 hover:bg-hover ${secondaryStacked ? stackedCls : ''}`}
          trigger={<><MoreHorizontal size={18} aria-hidden /><span aria-hidden>עוד</span></>}
        >
          {(close) => (
            <>
              {job.url && <MenuItem close={close} icon={Copy} onSelect={copyLink}>העתקת הקישור</MenuItem>}
              {completed && !manual && <MenuItem close={close} icon={RefreshCw} hint="סריקה וניתוח מההתחלה" onSelect={reanalyze}>ניתוח מחדש</MenuItem>}
              {onDelete && <MenuItem close={close} icon={Trash2} tone="danger" onSelect={remove}>מחיקת המשרה</MenuItem>}
            </>
          )}
        </Menu>
        {verdict === 'yes' && completed && pending && <span className="sr-only">ה-AI ממליץ להגיש</span>}
      </footer>
    </div>
  );
};

export default JobDetail;
