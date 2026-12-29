import React from 'react';
import { CalendarCheck, CircleSlash, Columns3, Phone, Send, Undo2, XCircle } from 'lucide-react';
import Button from '../ui/Button';
import { RowScore } from '../ui/Score';
import { MetaLine } from '../ui/Meta';
import { useExitingItems } from '../../hooks/useExitingItems';
import { applicationMeta, isOffBoard } from '../../utils/applications';
import { jobHeading, jobKey } from '../../utils/jobView';

// אייקון לכל תוצאה: המצב לא נשען על צבע. דחייה ניטרלית בכוונה (אדום שמור לכשלים ולחוסמים)
const OUTCOME_ICONS = {
  applied: Send, phone_screen: Phone, interview: CalendarCheck, rejected: XCircle, ghosted: CircleSlash, not_relevant: Undo2,
};
export const OutcomeIcon = ({ status, size = 13 }) => {
  const Icon = OUTCOME_ICONS[status] || Send;
  return <Icon size={size} className="shrink-0 text-ink-3" aria-hidden />;
};

const Row = ({ job, now, onOpen, onReturnToBoard }) => {
  const { title, sub, titleIsUrl } = jobHeading(job);
  const [label, ...rest] = applicationMeta(job, now);
  if (!onReturnToBoard && isOffBoard(job)) rest.push('לא בלוח');
  return (
    <div className="flex items-center gap-2 pe-5 max-sm:pe-3 hover:bg-hover">
      <button type="button" onClick={() => onOpen(job)} className="flex-1 min-w-0 min-h-[60px] flex items-center gap-4 max-sm:gap-2.5 ps-5 max-sm:ps-3 py-2.5 text-start active:bg-line/60 focus-visible:-outline-offset-2">
        <RowScore score={job.suitability_score} size="sm" />
        <span className="flex-1 min-w-0 flex flex-col">
          <span className={`truncate ${titleIsUrl ? 'font-mono text-[13px] text-ink-2' : 'font-semibold'}`} dir="auto">{title}</span>
          {sub && <span className="truncate text-[13px] text-ink-2" dir="auto">{sub}</span>}
          <span className="flex items-center gap-1.5 min-w-0 text-[13px] text-ink-2" data-outcome={job.application_status}>
            <OutcomeIcon status={job.application_status} />
            <MetaLine className="truncate" items={[<span key="label" className="font-medium text-ink">{label}</span>, ...rest]} />
          </span>
        </span>
      </button>
      {onReturnToBoard && (
        <Button size="sm" variant="secondary" onClick={() => onReturnToBoard(job)} aria-label={`החזרה ללוח: ${title}`}>
          <Columns3 size={15} aria-hidden />ללוח
        </Button>
      )}
    </div>
  );
};

// כל הגשה, פתוחה או סגורה (T59). לחיצה פותחת את דף המשרה המשותף, וחזרה מובילה לכאן.
// onReturnToBoard: כפתור בכל שורה, ברשימה של מה שהורד מהלוח. resetKey: מעבר בין סינונים מחליף את השורות מיד, בלי אנימציית יציאה
const ApplicationsList = ({ jobs, now, onOpen, onReturnToBoard, resetKey }) => {
  const rows = useExitingItems(jobs, jobKey, resetKey);
  return (
    <ul className="bg-surface rounded-lg shadow-[0_0_0_1px_var(--line)] overflow-hidden">
      {rows.map(({ item, key, exiting }) => (
        <li key={key} className={`border-b border-line last:border-b-0 ${exiting ? 'row-exit' : ''}`} aria-hidden={exiting || undefined} inert={exiting || undefined}>
          <Row job={item} now={now} onOpen={onOpen} onReturnToBoard={onReturnToBoard} />
        </li>
      ))}
    </ul>
  );
};

export default ApplicationsList;
