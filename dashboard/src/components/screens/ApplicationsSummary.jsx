import React, { useState } from 'react';
import { ChevronDown, RefreshCw } from 'lucide-react';
import Button from '../ui/Button';
import { useApplicationStats } from '../../hooks/useApplicationStats';
import { SMALL_SAMPLE_TEXT, statsKey, statsView } from '../../utils/applicationStats';

const Figure = ({ label, value }) => (
  <div className="flex flex-col-reverse items-center gap-0.5 min-w-0 border-s border-line first:border-s-0">
    <dt className="text-xs text-ink-2 whitespace-nowrap">{label}</dt>
    <dd className="num text-[22px] font-semibold leading-tight">{value}</dd>
  </div>
);

const Group = ({ id, title, groups }) => (
  <section aria-labelledby={id} className="min-w-0">
    <h3 id={id} className="text-[13px] font-bold pb-2">{title}</h3>
    <ul>
      {groups.map((g) => (
        <li key={g.key} className="flex flex-col gap-0.5 py-2 border-t border-line text-[13px]">
          <span className="flex items-baseline gap-2">
            <bdi className="font-semibold min-w-0 truncate">{g.label}</bdi>
            <span className="text-ink-2 whitespace-nowrap">{g.total === 1 ? 'הגשה אחת' : `${g.total} הגשות`}</span>
            <span className={`ms-auto whitespace-nowrap ${g.rate === null ? 'text-xs text-ink-3' : 'font-semibold'}`}>
              {g.rate === null ? SMALL_SAMPLE_TEXT : `${g.rate}% הגיעו לשיחה`}
            </span>
          </span>
          <span className="text-ink-2">{g.positive} לשיחה או לראיון · {g.rejected} נדחו · {g.noResponse} ללא מענה</span>
        </li>
      ))}
    </ul>
  </section>
);

// מה קרה עם מה שהוגש (T59): ארבעה מספרים ואחוז מענה, והפירוט לפי ציון ומקור מקופל.
// טעינה או שגיאה כאן לא חוסמות את הרשימה. מדגם קטן: מספרים בלי אחוזים
const ApplicationsSummary = ({ jobs, applications, loading }) => {
  const { status, stats, retry } = useApplicationStats(loading ? null : statsKey(jobs));
  const [open, setOpen] = useState(false);
  const view = statsView(stats, applications);

  if (!view) {
    if (status === 'loading') return <div className="skeleton h-[114px] rounded-lg" aria-hidden />;
    if (status !== 'error') return null;
    return (
      <div role="status" className="flex flex-wrap items-center gap-x-3 gap-y-2 text-[13px] text-ink-2">
        סיכום ההגשות לא נטען.
        <Button size="sm" variant="secondary" onClick={retry}><RefreshCw size={14} aria-hidden />נסה שוב</Button>
      </div>
    );
  }

  const facts = [
    `${view.waiting} עוד ממתינות`,
    view.median && `תשובה ראשונה אחרי ${view.median} (חציון)`,
  ].filter(Boolean);

  return (
    <section aria-labelledby="summary-h" className="bg-surface rounded-lg shadow-[0_0_0_1px_var(--line)]">
      <h2 id="summary-h" className="sr-only">סיכום ההגשות</h2>
      <dl className="grid grid-cols-4 py-3">
        <Figure label="הוגשו" value={view.total} />
        <Figure label="נענו" value={view.answered} />
        <Figure label="נדחו" value={view.rejected} />
        <Figure label="ללא מענה" value={view.noResponse} />
      </dl>
      <div className="flex items-center gap-3 border-t border-line ps-5 pe-2 max-sm:ps-4 py-1">
        <p className="flex-1 min-w-0 py-1.5 text-[13px] text-ink-2 leading-snug">
          {view.answerRate === null
            ? <>אחוז מענה: {SMALL_SAMPLE_TEXT}</>
            : <strong className="font-semibold text-ink">{view.answerRate}% מענה</strong>}
          {facts.map((f) => <React.Fragment key={f}> · <bdi>{f}</bdi></React.Fragment>)}
        </p>
        <button
          type="button"
          onClick={() => setOpen((o) => !o)}
          aria-expanded={open}
          aria-controls="summary-details"
          className="shrink-0 h-9 touch:h-11 px-3 inline-flex items-center gap-1 rounded-md text-[13px] font-semibold text-accent hover:bg-hover"
        >
          פירוט<ChevronDown size={15} className={`transition-transform ${open ? 'rotate-180' : ''}`} aria-hidden />
        </button>
      </div>
      {open && (
        <div id="summary-details" className="state-fade border-t border-line px-5 max-sm:px-4 pt-3.5 pb-3 flex flex-col gap-4">
          <div className="grid gap-x-8 gap-y-4 md:grid-cols-2">
            <Group id="by-score-h" title="לפי ציון ההתאמה בזמן ההגשה" groups={view.byScore} />
            <Group id="by-source-h" title="לפי מקור המשרה" groups={view.bySource} />
          </div>
          <p className="text-xs text-ink-3 leading-relaxed">
            נענו: בשיחה, בראיון או נדחו. "הגיעו לשיחה" כולל ראיון, וגם מה שנדחה אחר כך.
            {view.withdrawn > 0 && ` לא נספר: ${view.withdrawn} שוויתרת עליהן.`}
          </p>
        </div>
      )}
    </section>
  );
};

export default ApplicationsSummary;
