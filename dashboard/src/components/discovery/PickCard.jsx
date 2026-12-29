import React from 'react';
import { Bot, ExternalLink } from 'lucide-react';
import Button from '../ui/Button';
import { MetaLine } from '../ui/Meta';
import ProcessingTrack from '../ui/ProcessingTrack';
import { VerdictChip } from '../ui/Score';
import { Conditions, SalaryLine, StepTag } from '../job/CareerFacts';
import { relativeTime } from '../../utils/jobView';

// ערך עם תווית. null = ה-AI לא קבע (למשל "מעניין אותך" בלי הקשר אישי בפרופיל)
const Value = ({ label, value }) => (
  <div className="flex-1 min-w-0 flex flex-col-reverse px-3 first:ps-0 border-s border-line first:border-s-0">
    <dt className="text-xs text-ink-2">{label}</dt>
    <dd className="num text-lg font-semibold leading-snug">{value ?? <span className="text-ink-3 font-normal">לא ידוע</span>}{value !== null && value !== undefined && <span className="text-[13px] font-normal text-ink-3">%</span>}</dd>
  </div>
);

const State = ({ view }) => {
  const { state, job } = view;
  if (state?.kind === 'processing') {
    return <span className="inline-flex items-center gap-2 text-[13px] font-medium text-accent"><ProcessingTrack status={job.status} />{state.label}</span>;
  }
  return (
    <>
      {!state && <VerdictChip job={job} />}
      {state && <span className={`text-[13px] font-semibold ${state.kind === 'failed' ? 'text-danger' : 'text-ink-2'}`}>{state.label}</span>}
      {view.approved && <span className="inline-flex items-center gap-1 text-[13px] font-medium text-accent"><Bot size={14} aria-hidden />אישרת לסוכן להגיש</span>}
    </>
  );
};

// משרה אחת ב"נבחרות". כל הכרטיס פותח את דף המשרה. משרה שהוסרה מהרשימה: רק קישור לאתר
const PickCard = ({ view, now, onOpen }) => {
  const body = (
    <>
      <span className="flex items-start gap-3">
        <span className="flex-1 min-w-0">
          <span className="font-semibold leading-snug line-clamp-2"><bdi>{view.title}</bdi></span>
          <MetaLine wrap className="text-[13px] text-ink-2" items={[view.company, view.location, relativeTime(view.foundAt, now)]} />
        </span>
        <StepTag step={view.step} />
      </span>
      <dl className="flex">
        <Value label="סיכוי לראיון" value={view.chance} />
        <Value label="מעניין אותך" value={view.interest} />
      </dl>
      {view.reason && <span className="text-[13px] text-ink-2 leading-relaxed line-clamp-2"><bdi>{view.reason}</bdi></span>}
      {view.analyzed && <SalaryLine salary={view.salary} />}
      {view.analyzed && <Conditions items={view.conditions} />}
      <span className="mt-auto pt-0.5 flex flex-wrap items-center gap-x-3 gap-y-1.5 min-h-[22px]"><State view={view} /></span>
    </>
  );
  const cls = 'h-full w-full text-start bg-surface rounded-xl shadow-[0_0_0_1px_var(--line)] p-4 flex flex-col gap-2.5';
  if (!view.job) {
    return (
      <article className={`${cls} text-ink-2`}>
        {body}
        <Button size="sm" variant="secondary" href={view.url} className="self-start"><ExternalLink size={14} aria-hidden />לאתר המשרה</Button>
      </article>
    );
  }
  return (
    <button type="button" onClick={() => onOpen(view.job)} className={`${cls} hover:shadow-[0_0_0_1px_var(--line-strong)] active:bg-hover transition-shadow`} data-testid="pick-card">
      {body}
    </button>
  );
};

export default PickCard;
