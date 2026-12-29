import React, { useState } from 'react';
import { ArrowLeft, Columns3, Inbox, ListChecks, SearchX } from 'lucide-react';
import Button from '../ui/Button';
import FilterPill, { FilterBar } from '../ui/FilterPill';
import { EmptyState } from '../ui/Feedback';
import { RowScore } from '../ui/Score';
import { CloseMenu } from '../job/ApplicationStatus';
import AgentNote from '../job/AgentNote';
import { AgentSentMark } from '../job/AgentReason';
import ApplicationsList from './ApplicationsList';
import ApplicationsSummary from './ApplicationsSummary';
import { useExitingItems } from '../../hooks/useExitingItems';
import { PIPELINE_STAGES, STATUS_CONFIG } from '../../constants/statusConfig';
import { OUTCOMES, isOffBoard, isOnBoard, matchesOutcome, sortApplications } from '../../utils/applications';
import { daysSince, isStaleApplication, jobHeading, jobKey } from '../../utils/jobView';

const sinceLabel = (job, now) => {
  const stage = job.application_status;
  const ref = stage === 'applied' ? (job.applied_at || job.updated_at) : job.updated_at;
  const d = daysSince(ref, now);
  if (d === null) return '';
  const when = d === 0 ? 'היום' : d === 1 ? 'אתמול' : `לפני ${d} ימים`;
  if (stage === 'applied') return `הוגש ${when}`;
  return d === 0 ? 'עבר לשלב הזה היום' : `בשלב הזה ${d === 1 ? 'מאתמול' : `${d} ימים`}`;
};

const AppCard = ({ job, now, onOpen, onUpdateStatus }) => {
  const { title, sub } = jobHeading(job);
  const next = PIPELINE_STAGES[PIPELINE_STAGES.indexOf(job.application_status) + 1];
  return (
    <article className="bg-surface rounded-xl shadow-[0_0_0_1px_var(--line)] p-3 flex flex-col gap-1.5">
      <button type="button" onClick={() => onOpen(job)} className="text-start flex gap-3 items-center rounded-md -m-1 p-1 touch:min-h-12 hover:bg-hover active:bg-line/60">
        <span className="flex-1 min-w-0">
          <span className="block truncate font-semibold" dir="auto">{title}</span>
          <span className="block truncate text-[13px] text-ink-2" dir="auto">{sub || 'חברה לא ידועה'}</span>
        </span>
        <RowScore score={job.suitability_score} size="sm" />
      </button>
      {isStaleApplication(job, now) && (
        <span className="self-start text-xs font-semibold text-warn bg-warn-soft rounded-full px-2 leading-5">אין עדכון 14+ יום</span>
      )}
      <AgentSentMark job={job} />
      <AgentNote job={job} now={now} compact />
      <div className="flex items-center gap-1.5 touch:gap-2">
        <span className="flex-1 min-w-0 text-[13px] text-ink-2 truncate">
          {sinceLabel(job, now)}{!next && ' · השלב האחרון'}
        </span>
        {next && (
          <Button size="sm" variant="secondary" className="justify-center !bg-accent-soft !text-accent !border-transparent font-semibold" onClick={() => onUpdateStatus(job.url, next)}>
            {STATUS_CONFIG[next].label}<ArrowLeft size={14} aria-hidden />
          </Button>
        )}
        <CloseMenu job={job} onUpdateStatus={onUpdateStatus} compact />
      </div>
    </article>
  );
};

// B3: המפתח כולל את השלב, כך שכרטיס שקודם / נסגר יוצא מהעמודה הקודמת באנימציה קצרה
const cardKey = (j) => `${j.application_status}:${jobKey(j)}`;

// הלוח: עמודה לכל שלב פתוח. לחיצה על השלב הבא מקדמת; "סגירה" מסיימת, וההגשה נשארת ב"הכל".
const Board = ({ jobs, now, loading, onOpenJob, onUpdateStatus }) => {
  const cards = useExitingItems(jobs, cardKey);
  const columns = PIPELINE_STAGES.map((k) => ({ key: k, label: STATUS_CONFIG[k].label, items: cards.filter((c) => c.item.application_status === k) }));
  return (
    <div className="grid gap-4 max-md:gap-3 grid-cols-1 md:grid-cols-3">
      {columns.map((c, ci) => (
        <section key={c.key} aria-labelledby={`col-${c.key}`} className="flex flex-col gap-2 min-w-0">
          <div className="flex items-center gap-2 h-7 px-1">
            <h2 id={`col-${c.key}`} className="text-sm font-bold">{c.label}</h2>
            <span className="num text-xs font-semibold bg-surface shadow-[0_0_0_1px_var(--line)] rounded-full px-2 leading-5">{c.items.filter((e) => !e.exiting).length}</span>
            <span className="flex-1 h-px bg-line" />
            {ci < PIPELINE_STAGES.length - 1 && <ArrowLeft size={14} className="text-ink-3 max-md:hidden" aria-hidden />}
          </div>
          {loading && <div className="skeleton h-28 rounded-xl" aria-hidden />}
          {!loading && c.items.length === 0 && (
            <div className="max-md:hidden rounded-xl border border-dashed border-line-strong/60 text-ink-2 text-[13px] px-4 py-6 text-center">ריק</div>
          )}
          {c.items.map(({ item: j, key, exiting }) => (exiting ? (
            <div key={key} className="row-exit" aria-hidden inert>
              <AppCard job={j} now={now} onOpen={() => {}} onUpdateStatus={() => {}} />
            </div>
          ) : (
            <AppCard key={key} job={j} now={now} onOpen={onOpenJob} onUpdateStatus={onUpdateStatus} />
          )))}
        </section>
      ))}
    </div>
  );
};

// הזיכרון של כל מה שהוגש (T59): סיכום, ואז סינון אחד לפי תוצאה. "פתוחות" = הלוח (ומתחתיו מה שהורד ממנו),
// וכל שאר הסינונים = רשימה, כולל הגשות סגורות ובארכיון.
// jobs: ההגשות אחרי החיפוש. allJobs: כל המשרות, לסיכום (הוא לא מושפע מהחיפוש).
// לחיצה על הגשה פותחת את דף המשרה המשותף (onOpenJob, T28)
const ApplicationsScreen = ({ jobs, allJobs, applications, now, loading, onUpdateStatus, onOpenJob, onNavigate, searching }) => {
  const [outcome, setOutcome] = useState('open');
  const inOutcome = (id) => jobs.filter((j) => matchesOutcome(j, id));
  const board = jobs.filter(isOnBoard);
  const offBoard = sortApplications(jobs.filter(isOffBoard), 'open');
  // המונה של "פתוחות" הוא מה שעל הלוח, כמו בתפריט ובסקירה. למה שהורד ממנו יש כותרת ומונה משלו
  const counts = Object.fromEntries(OUTCOMES.map((o) => [o.id, o.id === 'open' ? board.length : inOutcome(o.id).length]));
  const returnToBoard = (job) => onUpdateStatus(job.url, job.application_status, false);

  if (!loading && jobs.length === 0) {
    return searching ? (
      <EmptyState icon={SearchX} title="אין הגשות שמתאימות לחיפוש" className="flex-1" />
    ) : (
      <EmptyState
        icon={Columns3}
        title="עוד לא הגשת לאף משרה"
        className="flex-1"
        action={<Button variant="primary" onClick={() => onNavigate('active')}><Inbox size={16} aria-hidden />למשרות לבדיקה</Button>}
      >
        כשמסמנים "הגשתי" על משרה, היא עוברת לכאן ונשארת: גם אחרי דחייה, וגם אם לא חזרו אליך.
      </EmptyState>
    );
  }

  const showAll = <Button variant="secondary" onClick={() => setOutcome('all')}><ListChecks size={16} aria-hidden />לכל ההגשות · <span className="num">{counts.all}</span></Button>;
  return (
    <div className="px-7 max-sm:px-4 py-5 max-sm:py-4 flex flex-col gap-4">
      {!searching && <ApplicationsSummary jobs={allJobs} applications={applications} loading={loading} />}

      <FilterBar label="סינון לפי תוצאה">
        {OUTCOMES.filter((o) => ['open', 'all', outcome].includes(o.id) || counts[o.id] > 0).map((o) => (
          <FilterPill key={o.id} label={o.label} count={counts[o.id]} active={outcome === o.id} onClick={() => setOutcome(o.id)} />
        ))}
      </FilterBar>

      {outcome === 'open' ? (
        <>
          {loading || board.length > 0 ? (
            <Board jobs={board} now={now} loading={loading} onOpenJob={onOpenJob} onUpdateStatus={onUpdateStatus} />
          ) : (
            <EmptyState icon={searching ? SearchX : Columns3} title={searching ? 'אין הגשות פתוחות שמתאימות לחיפוש' : 'אין הגשות פתוחות על הלוח'} action={showAll}>
              {searching ? 'יש התאמות בהגשות אחרות.' : 'כל מה שהוגש כבר נסגר או הורד מהלוח.'}
            </EmptyState>
          )}
          {offBoard.length > 0 && (
            <section aria-labelledby="off-board-h" className="flex flex-col gap-2 pt-1">
              <h2 id="off-board-h" className="text-sm font-bold px-1">פתוחות שהורדו מהלוח · <span className="num">{offBoard.length}</span></h2>
              <ApplicationsList jobs={offBoard} now={now} onOpen={onOpenJob} onReturnToBoard={returnToBoard} />
            </section>
          )}
        </>
      ) : counts[outcome] > 0 ? (
        <ApplicationsList
          jobs={sortApplications(inOutcome(outcome), outcome)}
          now={now}
          onOpen={onOpenJob}
          onReturnToBoard={returnToBoard}
          resetKey={outcome}
        />
      ) : (
        <EmptyState icon={searching ? SearchX : ListChecks} title="אין הגשות בסינון הזה" action={showAll} />
      )}
    </div>
  );
};

export default ApplicationsScreen;
