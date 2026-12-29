import React from 'react';
import { ArrowRight, SearchX } from 'lucide-react';
import Dialog from '../ui/Dialog';
import Button from '../ui/Button';
import { EmptyState } from '../ui/Feedback';
import JobDetail from './JobDetail';
import { StatusMenu } from './ApplicationStatus';
import { jobHeading, jobKey } from '../../utils/jobView';
import { jobContext } from '../../utils/jobRoute';
import { STALE_REASON } from '../../utils/feed';

// דף המשרה (T28): המקום היחיד שמרנדר את JobDetail. נפתח מכל מסך (onOpenJob ב-JobDashboard),
// לכל משרה בכל סטטוס, והפעולות לפי המצב שלה (jobContext): החלטה / מעקב הגשה / ארכיון.
// layout="page": במובייל (< md) מסך מלא עם "חזרה", בדסקטופ פאנל צד. layout="pane": בתוך מסך "לבדיקה" בדסקטופ.

const JobBody = ({ job, layout, handlers }) => {
  const context = jobContext(job);
  const detail = (
    <JobDetail
      key={jobKey(job)}
      job={job}
      context={context}
      layout={layout === 'pane' ? 'pane' : 'sheet'}
      onAction={handlers.onAction}
      onDelete={handlers.onDelete}
      onUpdateStatus={handlers.onUpdateStatus}
      onRetry={handlers.onRetry}
      onUndo={handlers.onUndo}
      onAgentApproval={handlers.onAgentApproval}
      onDecided={handlers.onDecided}
    />
  );
  if (context !== 'archive') return detail;
  return (
    <div className="flex flex-col">
      <div className="px-5 max-sm:px-4 pt-3 pb-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px] text-ink-2">
        סטטוס: <StatusMenu job={job} onUpdateStatus={handlers.onUpdateStatus} />
        {job.user_action === 'stale' && <span className="text-ink-3">· {STALE_REASON}</span>}
      </div>
      {detail}
    </div>
  );
};

const Missing = ({ loading, onClose }) => (loading ? (
  <div className="p-6 flex flex-col gap-4" aria-hidden>
    <span className="skeleton h-3 w-48" /><span className="skeleton h-7 w-2/3" /><span className="skeleton h-36 w-full rounded-lg" />
  </div>
) : (
  <EmptyState
    icon={SearchX}
    title="המשרה לא נמצאה"
    action={<Button variant="secondary" onClick={onClose}><ArrowRight size={16} aria-hidden />חזרה</Button>}
  >
    ייתכן שהיא נמחקה, או שהקישור שגוי.
  </EmptyState>
));

// job: המשרה מהרשימה, או null (עוד בטעינה / לא קיימת).
// handlers: onAction, onDelete, onUpdateStatus, onRetry, onDecided, onUndo (ביטול "הגשתי" / "לא רלוונטי", T31a),
// onAgentApproval (T62)
const JobPage = ({ open = true, job, loading = false, layout = 'page', onClose, ...handlers }) => {
  if (layout === 'pane') return job ? <JobBody job={job} layout="pane" handlers={handlers} /> : null;
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={job ? jobHeading(job).title : 'משרה'}
      hideTitle
      variant="sheet"
      backLabel="חזרה"
    >
      {job ? <JobBody job={job} layout="page" handlers={handlers} /> : <Missing loading={loading} onClose={onClose} />}
    </Dialog>
  );
};

export default JobPage;
