import React from 'react';
import { AlertCircle, ArrowLeft, Edit3, ExternalLink, Loader2, RefreshCw, Send, Trash2 } from 'lucide-react';
import ProcessingTrack from '../ui/ProcessingTrack';
import { RowReason } from '../job/JobRow';
import Button from '../ui/Button';
import { FAILED_STATUS_LABELS, PIPELINE_STATUS_LABELS, isWorking, needsManualContent } from '../../constants/jobStatus';
import { cleanTitle, cleanCompany, jobHost, scoreBand, SCORE_BANDS } from '../../utils/jobView';
import { jobDisplayName } from '../../utils/queueView';
import { feedExclusion } from '../../utils/feed';
import { applicationMeta } from '../../utils/applications';

const runName = (job) => {
  const title = cleanTitle(job.job_title);
  const company = cleanCompany(job.company);
  if (title && company) return `${title} · ${company}`;
  return title || company || jobHost(job) || jobDisplayName(job);
};

// שורה בניטור החי: נקודות הצינור, שם, ומצב. גובה קבוע; שינוי מצב מתחלף ברכות במקום.
// משרה שכבר טופלה (הגשת / לא רלוונטית / ירדה מהפיד, T27) מוצגת מקוצרת עם תווית, לא כמשרה חדשה.
// לחיצה פותחת את דף המשרה בכל מצב, גם בעיבוד (T28).
// משרה חדשה שהניתוח שלה הסתיים: שורה שנייה עם צ'יפ ההמלצה והחוסם הראשון (T31a), כמו ברשימת הבדיקה.
export const RunRow = ({ job, onOpen }) => {
  const done = job.status === 'COMPLETED';
  const handled = feedExclusion(job);
  const band = done && !handled ? scoreBand(job.suitability_score) : null;
  const label = handled ? handled.label : done && band ? `ציון ${job.suitability_score}` : PIPELINE_STATUS_LABELS[job.status] || 'מעבד';
  const analyzed = Boolean(band);
  const content = (
    <>
      <ProcessingTrack status={job.status} />
      <span className={`min-w-0 truncate ${handled ? 'text-ink-3' : 'font-medium'}`} dir="auto">{runName(job)}</span>
      <span
        key={handled ? handled.kind : job.status}
        className={`state-fade text-xs whitespace-nowrap ${handled ? 'text-ink-3' : done ? 'font-semibold text-ink' : isWorking(job.status) ? 'font-semibold text-accent' : 'text-ink-2'}`}
        data-feed={handled ? handled.kind : undefined}
      >
        {band && <span className={`inline-block size-2 rounded-full me-1.5 ${SCORE_BANDS[band].fill}`} aria-hidden />}
        {label}
      </span>
      {/* שורה שנייה מתחת לשם ולציון, ברוחב שלהם יחד */}
      {analyzed && <RowReason job={job} className="state-fade col-start-2 col-span-2" />}
    </>
  );
  // גריד: נקודות | שם | מצב, והשורה השנייה (אחרי ניתוח) מתחת לשם ולמצב
  const cls = `w-full ${handled ? 'h-9 touch:h-11' : analyzed ? 'min-h-11 py-2.5' : 'h-11'} grid grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1.5 px-3.5 rounded-md text-start`;
  return onOpen ? (
    <button type="button" onClick={() => onOpen(job)} className={`${cls} hover:bg-hover`} data-testid="queue-item" data-status={job.status}>{content}</button>
  ) : (
    <div className={cls} data-testid="queue-item" data-status={job.status}>{content}</div>
  );
};

// קישור שכבר הוגש (T59): "סריקה מחדש" היא מחיקה והוספה, והייתה מוחקת את ההגשה עם כל ההיסטוריה שלה.
// במקומה: לדף המשרה, או ניתוח מחדש (retry) ששומר את השורה. job = ההגשה, מ-rescanPlan
const AppliedActions = ({ job, onOpen, onRetry, busy }) => (
  <>
    <Button size="sm" variant="primary" onClick={() => onOpen(job)}>לדף המשרה<ArrowLeft size={14} aria-hidden /></Button>
    <Button size="sm" variant="secondary" onClick={() => onRetry(job.url)} disabled={busy}><RefreshCw size={14} aria-hidden />ניתוח מחדש</Button>
  </>
);
const AppliedLine = ({ job, now }) => (
  <p className="text-[13px] text-ink"><strong className="font-semibold">כבר הגשת.</strong> <bdi>{runName(job)}</bdi> · {applicationMeta(job, now).join(' · ')}</p>
);

// משרה שנכשלה: מוצמדת לראש הניטור, עם הסבר ופעולות גלויות תמיד
// plan: מה מותר לעשות בכפילות (rescanPlan)
export const FailedRunItem = ({ job, plan, now, onOpen, onFix, onRetry, onRescan, onDelete, busy }) => {
  const duplicate = job.status === 'DUPLICATE';
  const applied = duplicate && plan?.kind === 'applied' ? plan.job : null;
  const manual = needsManualContent(job.status);
  return (
    <div className={`rounded-[10px] px-3.5 py-3 flex flex-col gap-2.5 ${duplicate ? 'bg-warn-soft' : 'bg-danger-soft'}`} data-testid="queue-item" data-status={job.status}>
      <div className="flex items-center gap-3">
        <ProcessingTrack status={job.status} />
        {onOpen ? (
          <button type="button" onClick={() => onOpen(job)} className="flex-1 min-w-0 truncate font-semibold text-start hover:underline touch:min-h-11" dir="auto">{runName(job)}</button>
        ) : (
          <span className="flex-1 min-w-0 truncate font-semibold" dir="auto">{runName(job)}</span>
        )}
        <span className={`text-xs font-semibold whitespace-nowrap ${duplicate ? 'text-warn' : 'text-danger'}`}>{PIPELINE_STATUS_LABELS[job.status]}</span>
      </div>
      <p className="text-[13px] text-ink leading-relaxed break-words">
        {duplicate
          ? (job.error_log || 'המשרה כבר קיימת במערכת (קישור זהה או חלופי).')
          : <>{job.error_log || FAILED_STATUS_LABELS[job.status]}{manual && ' אם יש לך את טקסט המשרה, אפשר להדביק אותו ולנתח ידנית.'}</>}
      </p>
      {applied && <AppliedLine job={applied} now={now} />}
      <div className="flex flex-wrap items-center gap-2">
        {applied ? (
          <AppliedActions job={applied} onOpen={onOpen} onRetry={onRetry} busy={busy} />
        ) : duplicate ? (
          <Button size="sm" variant="primary" onClick={() => onRescan(job)} disabled={busy}><RefreshCw size={14} aria-hidden />סריקה מחדש</Button>
        ) : (
          <>
            <Button size="sm" variant="primary" onClick={() => onFix(job)}><Edit3 size={14} aria-hidden />הדבקת טקסט ידנית</Button>
            <Button size="sm" variant="secondary" onClick={() => onRetry(job.url)} disabled={busy}>
              {busy ? <Loader2 size={14} className="animate-spin" aria-hidden /> : <RefreshCw size={14} aria-hidden />}נסה שוב
            </Button>
          </>
        )}
        {job.url?.startsWith('http') && (
          <a href={job.url} target="_blank" rel="noopener noreferrer" className="text-[13px] text-accent hover:underline inline-flex items-center gap-1 px-1 touch:h-11 touch:px-2">
            לקישור<ExternalLink size={12} aria-hidden />
          </a>
        )}
        <span className="flex-1" />
        <Button size="iconSm" variant="ghost" onClick={() => onDelete(job)} aria-label="מחיקת המשרה" title="מחיקה">
          <Trash2 size={15} aria-hidden />
        </Button>
      </div>
    </div>
  );
};

// קישור שנדחה כי כבר נסרק בעבר (מתשובת השרת על השליחה). plan: מה מותר לעשות בו (rescanPlan)
export const DuplicateLinkItem = ({ dup, plan, now, onOpen, onRetry, onRescan, onDismiss, busy }) => {
  const applied = plan.kind === 'applied' ? plan.job : null;
  return (
    <div className={`rounded-[10px] px-3.5 py-3 flex flex-col gap-2 ${applied ? 'bg-accent-soft' : 'bg-warn-soft'}`} data-testid="duplicate-link" data-plan={plan.kind}>
      <div className="flex items-center gap-2">
        {applied
          ? <Send size={15} className="text-accent shrink-0" aria-hidden />
          : <AlertCircle size={15} className="text-warn shrink-0" aria-hidden />}
        <span className={`text-xs font-semibold ${applied ? 'text-accent' : 'text-warn'}`}>{applied ? 'כבר הגשת' : 'נסרק בעבר'}</span>
        <span className="flex-1 min-w-0 truncate font-mono text-xs text-ink-2" dir="ltr" title={dup.url}>{dup.url}</span>
      </div>
      {applied
        ? <p className="text-[13px] text-ink"><bdi className="font-semibold">{runName(applied)}</bdi> · {applicationMeta(applied, now).join(' · ')}</p>
        : dup.date && <p className="text-[13px] text-ink">נסרק לאחרונה: <span className="num">{dup.date}</span></p>}
      <div className="flex flex-wrap gap-2">
        {applied
          ? <AppliedActions job={applied} onOpen={onOpen} onRetry={onRetry} busy={busy} />
          : <Button size="sm" variant="primary" onClick={() => onRescan(dup)} disabled={busy}><RefreshCw size={14} aria-hidden />סריקה מחדש</Button>}
        <Button size="sm" variant="ghost" onClick={() => onDismiss(dup.url)}>התעלמות</Button>
      </div>
    </div>
  );
};
