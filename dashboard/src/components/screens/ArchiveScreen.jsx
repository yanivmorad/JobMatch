import React, { useState } from 'react';
import { Archive, Ban, CircleSlash, Clock, RotateCcw, SearchX, Trash2, XCircle } from 'lucide-react';
import Button from '../ui/Button';
import { RowScore } from '../ui/Score';
import { EmptyState } from '../ui/Feedback';
import { useConfirm } from '../../hooks/useConfirm';
import { useExitingItems } from '../../hooks/useExitingItems';
import { StatusMenu } from '../job/ApplicationStatus';
import { jobHeading, jobKey, reasonLine, shortDate } from '../../utils/jobView';
import { closeReason, sortByClosed } from '../../utils/screenView';
import { STALE_REASON } from '../../utils/feed';

const FILTERS = [
  { id: 'all', label: 'הכל' },
  { id: 'not_relevant', label: 'לא רלוונטי' },
  { id: 'ghosted', label: 'ללא מענה' },
  { id: 'rejected', label: 'דחייה' },
  { id: 'stale', label: 'ירדו מהפיד' },
  { id: 'other', label: 'אחר' },
];
const CLOSED = ['not_relevant', 'ghosted', 'rejected'];
// T27: השרת מעביר לארכיון משרה שלא סומנה 7 ימים, עם user_action='stale'
const isStale = (j) => j.user_action === 'stale';
const matches = (j, f) => {
  if (f === 'all') return true;
  if (f === 'stale') return isStale(j);
  if (f === 'other') return !CLOSED.includes(j.application_status) && !isStale(j);
  return j.application_status === f;
};

// אייקון ניטרלי לסיבת הסגירה (לא נשען על צבע בלבד)
const CLOSE_ICONS = { not_relevant: Ban, stale: Clock, rejected: XCircle, ghosted: CircleSlash, other: Archive };
const CloseIcon = ({ kind }) => {
  const Icon = CLOSE_ICONS[kind] || Archive;
  return <Icon size={13} className="shrink-0 text-ink-3" aria-hidden />;
};

// לחיצה על משרה פותחת את דף המשרה המשותף (onOpenJob, T28)
const ArchiveScreen = ({ jobs, now, loading, onRestore, onUpdateStatus, onOpenJob, onClearHistory, searching }) => {
  const [filter, setFilter] = useState('all');
  const [confirm, confirmEl] = useConfirm();

  const counts = Object.fromEntries(FILTERS.map((f) => [f.id, jobs.filter((j) => matches(j, f.id)).length]));
  const visible = sortByClosed(jobs.filter((j) => matches(j, filter)));
  // B3: שורה שהוחזרה ללוח יוצאת באנימציה קצרה, לא נעלמת בבת אחת. מעבר סינון: מיד
  const rows = useExitingItems(visible, jobKey, filter);

  const clear = async () => {
    const ok = await confirm({
      title: `למחוק לצמיתות את כל ${jobs.length} המשרות בארכיון?`,
      body: 'הניקוי מוחק כל משרה בארכיון, כולל "ללא מענה" ו"דחייה", ולא רק "לא רלוונטי". אי אפשר לבטל. משרות שמחכות לבדיקה והגשות פתוחות לא נמחקות.',
      confirmLabel: 'מחיקת הארכיון',
      danger: true,
    });
    if (ok) onClearHistory();
  };

  if (!loading && jobs.length === 0) {
    return searching
      ? <EmptyState icon={SearchX} title="אין בארכיון משרות שמתאימות לחיפוש" className="flex-1" />
      : <EmptyState icon={Archive} title="הארכיון ריק" className="flex-1">משרות שסימנת "לא רלוונטי", שנסגרו בדחייה או בלי מענה, או שירדו מהפיד אחרי 7 ימים בלי סימון, יופיעו כאן. אפשר להחזיר כל אחת ללוח.</EmptyState>;
  }

  return (
    <div className="px-7 max-sm:px-4 py-5 max-sm:py-4 flex flex-col gap-3.5">
      {confirmEl}
      <div role="group" aria-label="סינון לפי סיבת סגירה" className="flex gap-1.5 touch:gap-2 overflow-x-auto -mx-1 px-1 pb-1">
        {FILTERS.filter((f) => f.id === 'all' || counts[f.id] > 0).map((f) => (
          <button
            key={f.id}
            type="button"
            aria-pressed={filter === f.id}
            onClick={() => setFilter(f.id)}
            className={`h-8 touch:h-11 px-3.5 touch:px-4 shrink-0 rounded-full text-[13px] whitespace-nowrap transition-[scale] duration-100 active:scale-[0.96] ${filter === f.id ? 'bg-ink text-ink-inverse font-semibold' : 'bg-surface border border-line-strong hover:bg-hover'}`}
          >
            {f.label} · <span className="num">{counts[f.id]}</span>
          </button>
        ))}
      </div>

      <div className="bg-surface rounded-lg shadow-[0_0_0_1px_var(--line)] overflow-hidden">
        <div className="max-md:hidden grid grid-cols-[56px_minmax(0,1fr)_150px_80px_128px] gap-4 px-5 py-2.5 text-xs font-semibold text-ink-2 border-b border-line">
          <span>ציון</span><span>משרה</span><span>סטטוס</span><span>נותחה</span><span className="sr-only">פעולות</span>
        </div>
        <ul>
          {loading && Array.from({ length: 8 }, (_, i) => <li key={i} className="h-[60px] px-5 flex items-center gap-4 border-b border-line" aria-hidden><span className="skeleton w-8 h-6" /><span className="skeleton h-3 w-1/2" /></li>)}
          {!loading && rows.map(({ item: j, exiting }) => {
            const { title, sub, titleIsUrl } = jobHeading(j);
            const reason = reasonLine(j);
            const closed = closeReason(j, now);
            const detail = reason.kind === 'blocker' ? `⊘ ${reason.text}` : reason.text;
            return (
              <li key={jobKey(j)} className={`border-b border-line last:border-b-0 ${exiting ? 'row-exit' : ''}`} aria-hidden={exiting || undefined} inert={exiting || undefined}>
                <div className="grid grid-cols-[56px_minmax(0,1fr)_auto] md:grid-cols-[56px_minmax(0,1fr)_150px_80px_128px] gap-x-4 items-center px-5 max-sm:px-3 max-sm:gap-x-2.5 min-h-[60px] py-2 hover:bg-hover">
                  <RowScore score={j.suitability_score} size="sm" />
                  <button type="button" onClick={() => onOpenJob(j)} className="text-start min-w-0 min-h-11 justify-center flex flex-col rounded-sm active:bg-line/60">
                    <span className={`truncate ${titleIsUrl ? 'font-mono text-[13px] text-ink-2' : 'font-semibold'}`} dir="auto">{title}</span>
                    {sub && <span className="truncate text-[13px] text-ink-2" dir="auto">{sub}</span>}
                    <span className="text-[13px] text-ink-2 flex items-center gap-1.5 min-w-0" data-close-kind={closed.kind}>
                      <CloseIcon kind={closed.kind} />
                      <bdi className="truncate">{closed.label}</bdi>
                      {closed.when && <span className="shrink-0 text-ink-3">·</span>}
                      {closed.when && <bdi className="shrink-0">{closed.when}</bdi>}
                    </span>
                    <span className="max-md:hidden truncate text-xs text-ink-3" dir="auto">{isStale(j) ? STALE_REASON : detail}</span>
                  </button>
                  <span className="max-md:hidden"><StatusMenu job={j} onUpdateStatus={onUpdateStatus} /></span>
                  <span className="max-md:hidden num text-[13px] text-ink-2">{shortDate(j.analyzed_at || j.created_at, now)}</span>
                  <span className="flex justify-end">
                    <Button size="sm" variant="secondary" className="max-md:min-w-11 max-md:justify-center touch:h-11" onClick={() => onRestore(j, 'none')} aria-label={`החזרה לבדיקה: ${title}`}>
                      <RotateCcw size={16} aria-hidden /><span className="max-md:hidden">החזרה לבדיקה</span>
                    </Button>
                  </span>
                </div>
              </li>
            );
          })}
        </ul>
      </div>

      {jobs.length > 0 && !searching && (
        <div className="flex flex-wrap items-center gap-3 px-4 py-3 rounded-[10px] border border-dashed border-line-strong">
          <span className="flex-1 min-w-60 text-[13px] text-ink-2">
            <strong className="text-ink font-semibold">ניקוי הארכיון</strong> · מוחק לצמיתות את כל {jobs.length} המשרות בארכיון. אי אפשר לבטל.
          </span>
          <Button size="sm" variant="danger" onClick={clear}><Trash2 size={14} aria-hidden />ניקוי…</Button>
        </div>
      )}
    </div>
  );
};

export default ArchiveScreen;
