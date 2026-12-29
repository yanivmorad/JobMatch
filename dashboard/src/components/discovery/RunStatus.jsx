import React from 'react';
import { AlertCircle, Loader2, Play, Radar } from 'lucide-react';
import Button from '../ui/Button';
import { BLOCKED_TEXT, errorText, lastRunView, nextRunText } from '../../utils/discovery';
import { relativeTime } from '../../utils/jobView';

const TONE = { info: 'text-ink-2', warn: 'text-warn', danger: 'text-danger' };

// איפה החיפוש עומד: רץ / מתי היה ומה יצא / מתי הבא, ו"סרוק עכשיו".
// blocked_by: בלי תיקון לא יקרה כלום, ולכן הפעולה הופכת לתיקון עצמו
const RunStatus = ({ overview, now, runError, onRun, onEnable, onSettings }) => {
  const { running, last_run: last, companies } = overview;
  const blocked = running ? null : overview.blocked_by;
  const result = lastRunView(last, running);
  const next = nextRunText(overview.next_run_at, now);
  const broken = companies.filter((c) => c.active && c.last_error).length;
  const tooSoon = Boolean(runError?.retryAt) && Date.parse(runError.retryAt) > now;

  return (
    <section aria-label="מצב החיפוש" className="bg-surface rounded-lg shadow-[0_0_0_1px_var(--line)] px-4 py-3.5 flex flex-wrap items-center gap-x-4 gap-y-3">
      <div className="flex-1 basis-64 min-w-0 flex flex-col gap-1 text-[13px]" aria-live="polite">
        <strong className="text-sm font-semibold flex items-center gap-2">
          {running
            ? <><Loader2 size={15} className="animate-spin text-accent" aria-hidden />מחפש עכשיו בלוחות של החברות</>
            : <><Radar size={15} className="text-ink-3" aria-hidden />{last ? `חיפוש אחרון: ${relativeTime(last.started_at, now)}` : 'החיפוש הראשון'}</>}
        </strong>
        <span className={TONE[result.tone]}>{result.text}</span>
        {blocked && <span className="text-warn">{BLOCKED_TEXT[blocked]}</span>}
        {!running && !blocked && (
          <span className="text-ink-3">{next && `${next}. `}הסריקה רצה פעם ביום, רק כשהשרת ער, ולכן השעה משוערת.</span>
        )}
        {broken > 0 && (
          <button type="button" onClick={onSettings} className="self-start text-start text-warn font-medium underline underline-offset-2 touch:min-h-11">
            {broken === 1 ? 'לוח של חברה אחת לא נקרא' : `הלוחות של ${broken} חברות לא נקראו`}. לפרטים
          </button>
        )}
        {runError && !running && (
          <span role="alert" className="text-danger font-medium flex items-start gap-1.5">
            <AlertCircle size={14} className="mt-0.5 shrink-0" aria-hidden />{errorText(runError, now)}
          </span>
        )}
      </div>
      {blocked === 'disabled' ? (
        <Button variant="primary" onClick={onEnable} className="max-sm:w-full justify-center">הפעלת החיפוש</Button>
      ) : blocked ? (
        <Button variant="primary" onClick={onSettings} className="max-sm:w-full justify-center">להגדרות החיפוש</Button>
      ) : (
        <Button variant="secondary" onClick={onRun} disabled={running || tooSoon} className="max-sm:w-full justify-center">
          <Play size={15} aria-hidden />{running ? 'מחפש…' : 'סרוק עכשיו'}
        </Button>
      )}
    </section>
  );
};

export default RunStatus;
