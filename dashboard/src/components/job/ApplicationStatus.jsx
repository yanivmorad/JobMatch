import React from 'react';
import { Archive, Check, ChevronDown, Columns3, Inbox } from 'lucide-react';
import { Menu, MenuItem } from '../ui/Feedback';
import { APPLICATION_STATUSES, PIPELINE_STAGES, STATUS_CONFIG } from '../../constants/statusConfig';
import { applicationLabel, isApplication, isOffBoard, isOnBoard } from '../../utils/applications';

// תפריט סגירה / העברה. הגשה (T59): דחייה, ללא מענה, ויתרתי, והורדה מהלוח או החזרה אליו. היא נשארת
// ברשימת ההגשות תמיד, ולכן אין "החזרה לבדיקה": היא מאפסת את זמן ההגשה בשרת.
// משרה שלא הוגשה: גם "לא רלוונטי", ארכיון והחזרה לבדיקה. משרה שכבר נסגרה: אותו תפריט מחליף את הסיבה
export const CloseMenu = ({ job, onUpdateStatus, compact = false }) => {
  const status = job.application_status || 'pending';
  const submitted = isApplication(job);
  const closed = STATUS_CONFIG[status]?.closed;
  const hint = (k) => {
    if (submitted) return 'נשארת ברשימת ההגשות';
    return APPLICATION_STATUSES.includes(k) ? 'עוברת להגשות' : 'עוברת לארכיון';
  };
  return (
    <Menu
      label={`${closed ? 'שינוי סטטוס' : 'סגירה או העברה'} של ${job.job_title || 'המשרה'}`}
      triggerClassName={`inline-flex items-center gap-1.5 rounded-md border border-line-strong bg-surface hover:bg-hover text-ink ${compact ? 'h-8 px-2.5 text-[13px]' : 'h-10 px-3 text-sm'} touch:h-11`}
      trigger={<>{closed ? 'שינוי סטטוס' : 'סגירה'}<ChevronDown size={14} aria-hidden /></>}
    >
      {(close) => (
        <>
          {['rejected', 'ghosted', 'not_relevant'].map((k) => (
            <MenuItem
              key={k}
              close={close}
              current={status === k}
              tone={k === 'rejected' ? 'danger' : undefined}
              hint={hint(k)}
              onSelect={() => onUpdateStatus(job.url, k)}
            >
              {submitted && k === 'not_relevant' ? 'ויתרתי' : STATUS_CONFIG[k].label}
            </MenuItem>
          ))}
          {(!submitted || isOnBoard(job) || isOffBoard(job)) && <div className="my-1 h-px bg-line" />}
          {isOnBoard(job) && (
            <MenuItem close={close} icon={Archive} hint="השלב נשמר, נשארת ברשימת ההגשות" onSelect={() => onUpdateStatus(job.url, status, true)}>
              הורדה מהלוח
            </MenuItem>
          )}
          {isOffBoard(job) && (
            <MenuItem close={close} icon={Columns3} hint="באותו שלב" onSelect={() => onUpdateStatus(job.url, status, false)}>
              החזרה ללוח
            </MenuItem>
          )}
          {!submitted && !job.is_archived && (
            <MenuItem close={close} icon={Archive} hint="שומר את השלב הנוכחי" onSelect={() => onUpdateStatus(job.url, status, true)}>
              העברה לארכיון
            </MenuItem>
          )}
          {!submitted && (
            <MenuItem close={close} icon={Inbox} hint="ממתין לבדיקה" onSelect={() => onUpdateStatus(job.url, 'pending')}>
              החזרה לבדיקה
            </MenuItem>
          )}
        </>
      )}
    </Menu>
  );
};

// שלב ההגשה כ-pipeline: הוגש ← שיחה טלפונית ← ראיון. כל שלב הוא כפתור שמעביר אליו.
const ApplicationStepper = ({ job, onUpdateStatus, size = 'md' }) => {
  const status = job.application_status || 'pending';
  const currentIndex = PIPELINE_STAGES.indexOf(status);
  const closed = STATUS_CONFIG[status]?.closed;
  const h = `${size === 'sm' ? 'h-8 text-[13px] px-2.5' : 'h-9 text-sm px-3'} touch:h-11`;
  return (
    <div className="flex flex-wrap items-center gap-2">
      <div role="group" aria-label="שלב ההגשה" className="inline-flex items-center gap-1 p-1 rounded-md bg-surface shadow-[0_0_0_1px_var(--line)] max-w-full overflow-x-auto">
        {PIPELINE_STAGES.map((k, i) => {
          const past = currentIndex > i;
          const current = currentIndex === i;
          return (
            <React.Fragment key={k}>
              {i > 0 && <span className="text-ink-3 text-xs" aria-hidden>←</span>}
              <button
                type="button"
                aria-current={current ? 'step' : undefined}
                aria-label={current ? `${STATUS_CONFIG[k].label} (השלב הנוכחי)` : `העברה ל${STATUS_CONFIG[k].label}`}
                onClick={() => !current && onUpdateStatus(job.url, k)}
                className={`${h} rounded-[6px] inline-flex items-center gap-1.5 whitespace-nowrap transition-colors ${
                  current ? 'bg-accent-soft text-accent font-semibold'
                    : past ? 'text-ink-2 hover:bg-hover'
                      : 'text-ink-3 outline-1 outline-dashed outline-line-strong -outline-offset-1 hover:text-ink hover:bg-hover'
                }`}
              >
                {past && <Check size={13} strokeWidth={2.6} aria-hidden />}
                {STATUS_CONFIG[k].label}
              </button>
            </React.Fragment>
          );
        })}
      </div>
      {closed && (
        <span className={`text-[13px] font-semibold ${status === 'rejected' ? 'text-danger' : 'text-ink-2'}`}>
          נסגר: {applicationLabel(job)}
        </span>
      )}
      <CloseMenu job={job} onUpdateStatus={onUpdateStatus} compact={size === 'sm'} />
    </div>
  );
};

export default ApplicationStepper;

// שינוי סטטוס ההגשה מהארכיון (כמו ה-select הקודם), עם הסבר מה יקרה. בארכיון יש רק משרות שלא הוגשו (T59)
const statusHint = (k) => {
  if (k === 'pending') return 'חוזרת לבדיקה';
  return APPLICATION_STATUSES.includes(k) ? 'עוברת להגשות' : 'נשארת בארכיון';
};
export const StatusMenu = ({ job, onUpdateStatus }) => {
  const current = job.application_status || 'pending';
  return (
    <Menu
      label={`סטטוס: ${STATUS_CONFIG[current]?.label || current}. שינוי`}
      triggerClassName={`h-8 touch:h-11 px-2.5 inline-flex items-center gap-1 rounded-md text-[13px] hover:bg-hover ${current === 'rejected' ? 'text-danger font-semibold' : 'text-ink-2'}`}
      trigger={<>{STATUS_CONFIG[current]?.label || current}<ChevronDown size={13} aria-hidden /></>}
    >
      {(close) => Object.entries(STATUS_CONFIG).map(([k, cfg]) => (
        <MenuItem
          key={k}
          close={close}
          current={k === current}
          tone={k === 'rejected' ? 'danger' : undefined}
          hint={statusHint(k)}
          onSelect={() => k !== current && onUpdateStatus(job.url, k)}
        >
          {cfg.label}
        </MenuItem>
      ))}
    </Menu>
  );
};
