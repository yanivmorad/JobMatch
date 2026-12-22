import React from 'react';
import { ArrowLeft, Columns3, Inbox, SearchX } from 'lucide-react';
import Button from '../ui/Button';
import { EmptyState } from '../ui/Feedback';
import { RowScore } from '../ui/Score';
import { CloseMenu } from '../job/ApplicationStatus';
import AgentNote from '../job/AgentNote';
import { AgentSentMark } from '../job/AgentReason';
import { useExitingItems } from '../../hooks/useExitingItems';
import { PIPELINE_STAGES, STATUS_CONFIG } from '../../constants/statusConfig';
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
  const status = job.application_status;
  const i = PIPELINE_STAGES.indexOf(status);
  const next = i >= 0 ? PIPELINE_STAGES[i + 1] : null;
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
          {next ? sinceLabel(job, now) : STATUS_CONFIG[status]?.closed ? `נסגר: ${STATUS_CONFIG[status].label}` : `${sinceLabel(job, now)} · השלב האחרון`}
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

// הגשות כ-pipeline: עמודה לכל שלב. לחיצה על שלב הבא מקדמת; "סגירה" מסיימת.
// לחיצה על כרטיס פותחת את דף המשרה המשותף (onOpenJob, T28)
// העמודה של כרטיס: שלב ב-pipeline, או "נסגרו"
const columnOf = (j) => (PIPELINE_STAGES.includes(j.application_status) ? j.application_status : 'closed');
// B3: המפתח כולל את העמודה, כך שכרטיס שקודם / נסגר יוצא מהעמודה הקודמת באנימציה קצרה
const cardKey = (j) => `${columnOf(j)}:${jobKey(j)}`;

const ApplicationsScreen = ({ jobs, now, loading, onUpdateStatus, onOpenJob, onNavigate, searching }) => {
  const cards = useExitingItems(jobs, cardKey);
  const inColumn = (k) => cards.filter((c) => columnOf(c.item) === k);

  const columns = PIPELINE_STAGES.map((k) => ({ key: k, label: STATUS_CONFIG[k].label, items: inColumn(k) }));
  const closed = inColumn('closed');
  if (closed.length) columns.push({ key: 'closed', label: 'נסגרו (לא בארכיון)', items: closed });

  if (!loading && jobs.length === 0) {
    return searching ? (
      <EmptyState icon={SearchX} title="אין הגשות שמתאימות לחיפוש" className="flex-1" />
    ) : (
      <EmptyState
        icon={Columns3}
        title="אין הגשות פתוחות"
        className="flex-1"
        action={<Button variant="primary" onClick={() => onNavigate('active')}><Inbox size={16} aria-hidden />למשרות לבדיקה</Button>}
      >
        כשמסמנים "הגשתי" על משרה, היא עוברת לכאן. כאן מקדמים אותה לשיחה טלפונית ולראיון, או סוגרים.
      </EmptyState>
    );
  }

  return (
    <div className="px-7 max-sm:px-4 py-5 max-sm:py-4">
      <div className="grid gap-4 max-md:gap-3 grid-cols-1 md:[grid-template-columns:repeat(var(--cols),minmax(0,1fr))]" style={{ '--cols': columns.length }}>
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
    </div>
  );
};

export default ApplicationsScreen;
