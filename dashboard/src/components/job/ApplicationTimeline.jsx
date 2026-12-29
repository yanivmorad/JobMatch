import React from 'react';
import { timelineItems } from '../../utils/applications';

// ההיסטוריה של ההגשה (T59): מה קרה, מתי ומי עדכן, מהישן לחדש. events מגיעים עם פרטי המשרה (T58).
// בלי אירועים לא מוצג כלום, גם לא כותרת
const ApplicationTimeline = ({ events, now }) => {
  const items = timelineItems(events, now);
  if (!items.length) return null;
  return (
    <section aria-label="היסטוריית ההגשה" className="state-fade" data-testid="application-timeline">
      <ol className="flex flex-col">
        {items.map((e, i) => {
          const last = i === items.length - 1;
          return (
            <li key={e.key} className={`relative flex gap-2.5 text-[13px] ${last ? '' : 'pb-2.5'}`}>
              {/* הקו שמחבר בין הנקודות */}
              {!last && <span className="absolute start-1 top-3 -bottom-1 w-px bg-line-strong/60" aria-hidden />}
              <span className={`relative mt-[5px] size-[9px] shrink-0 rounded-full ${last ? 'bg-accent' : 'bg-surface border-2 border-line-strong'}`} aria-hidden />
              <span className="flex flex-wrap items-baseline gap-x-2 min-w-0">
                <span className={last ? 'font-semibold' : ''}>{e.label}</span>
                <span className="text-ink-2">
                  <time dateTime={e.iso}>{e.when}</time>
                  {e.who && ` · ${e.who}`}
                  {e.estimated && ' · תאריך משוער'}
                </span>
              </span>
            </li>
          );
        })}
      </ol>
    </section>
  );
};

export default ApplicationTimeline;
