import React from 'react';
import { Ban } from 'lucide-react';
import { RowScore, VerdictChip } from '../ui/Score';
import { MetaLine } from '../ui/Meta';
import { jobHeading, reasonLine, relativeTime } from '../../utils/jobView';

// ההחלטה במבט אחד (T31a): צ'יפ המלצה + החוסם הראשון, עד שתי שורות (לא נחתך באמצע המשפט).
// משמש את שורות הרשימה (לבדיקה, הבאות בתור) ואת שורת הריצה שהסתיימה בקליטה.
export const RowReason = ({ job, className = '' }) => {
  const reason = reasonLine(job);
  const blocker = reason.kind === 'blocker';
  return (
    <span className={`flex items-start gap-1.5 ${className}`}>
      <VerdictChip job={job} />
      <span className={`flex-1 min-w-0 line-clamp-2 text-[13px] leading-[1.35] pt-0.5 ${blocker ? 'text-ink' : 'text-ink-2'}`}>
        {blocker && <Ban size={12} className="inline-block align-[-1px] me-1 text-danger" aria-label="חוסם:" />}
        <bdi>{reason.text}</bdi>
        {/* רווח שלא נשבר: ה-"·" לא נפתח שורה לבד */}
        {reason.more > 0 && <span className="text-ink-3">{' '}· עוד {reason.more}</span>}
      </span>
    </span>
  );
};

// שורת משרה שנותחה: ציון | כותרת / חברה · זמן יחסי / צ'יפ + החוסם הראשון.
// הגובה נקבע לפי התוכן (שורה או שתיים לחוסם), והתוכן יציב ברענון אוטומטי, כך שהרשימה לא קופצת.
const JobRow = React.forwardRef(function JobRow({ job, selected, onSelect, now, ...rest }, ref) {
  const { title, sub, titleIsUrl } = jobHeading(job);
  const when = relativeTime(job.analyzed_at || job.created_at, now);
  return (
    <button
      ref={ref}
      type="button"
      onClick={() => onSelect(job)}
      aria-current={selected ? 'true' : undefined}
      className={`w-full min-h-[78px] flex gap-3.5 items-start text-start ps-5 pe-5 max-sm:px-4 py-3 border-s-[3px] transition-colors ${selected ? 'bg-surface border-accent' : 'border-transparent hover:bg-hover'} active:bg-line/60 focus-visible:-outline-offset-2`}
      {...rest}
    >
      <RowScore score={job.suitability_score} />
      <span className="flex-1 min-w-0 flex flex-col gap-1">
        <span className={`truncate font-semibold ${titleIsUrl ? 'font-mono font-normal text-[13px] text-ink-2' : ''}`} dir="auto">{title}</span>
        {/* "מהסוכן": משרה שהסוכן שלח (agent_reason, T44). ההסבר המלא בדף המשרה */}
        <MetaLine className="-mt-0.5 truncate text-[13px] text-ink-2" items={[sub || 'חברה לא ידועה', when, job.agent_reason && 'מהסוכן', job.is_discovery && 'מהנבחרות']} />
        <RowReason job={job} />
      </span>
    </button>
  );
});

export const JobRowSkeleton = () => (
  <div className="h-[96px] flex gap-3.5 px-5 py-3.5 border-s-[3px] border-transparent" aria-hidden>
    <span className="skeleton w-10 h-7" />
    <span className="flex-1 flex flex-col gap-2 pt-0.5">
      <span className="skeleton h-3 w-[64%]" />
      <span className="skeleton h-2.5 w-[38%] opacity-70" />
      <span className="skeleton h-2.5 w-[52%] opacity-50" />
    </span>
  </div>
);

export default JobRow;
