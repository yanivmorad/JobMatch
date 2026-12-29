import React from 'react';
import { ArrowDown, ArrowUp, Banknote, Equal } from 'lucide-react';
import { NO_SALARY_TEXT, careerFacts } from '../../utils/careerFacts';

const STEP_STYLE = {
  upgrade: { cls: 'bg-go-soft text-go', icon: ArrowUp },
  parallel: { cls: 'bg-accent-soft text-accent', icon: Equal },
  step_down: { cls: 'bg-warn-soft text-warn', icon: ArrowDown },
};

// "שדרוג / מקבילה / ירידה" לעומת התפקיד היום. step מ-careerStep: בלי ערך ברור אין תג
export const StepTag = ({ step }) => {
  if (!step) return null;
  const { cls, icon: Icon } = STEP_STYLE[step.key];
  return (
    <span className={`shrink-0 inline-flex items-center gap-1 h-[22px] px-2 rounded-full text-xs font-semibold whitespace-nowrap ${cls}`}>
      <Icon size={12} strokeWidth={2.8} aria-hidden />{step.label}
    </span>
  );
};

// השכר כמו שנכתב במודעה, או שהוא לא צוין. אף פעם לא הערכה
export const SalaryLine = ({ salary }) => (
  <span className="flex items-center gap-1.5 min-w-0 text-sm">
    <Banknote size={15} className="shrink-0 text-ink-3" aria-hidden />
    {salary ? <bdi className="font-semibold break-words min-w-0">{salary}</bdi> : <span className="text-ink-2">{NO_SALARY_TEXT}</span>}
  </span>
);

export const Conditions = ({ items }) => (items.length ? (
  <ul aria-label="תנאים" className="flex flex-wrap gap-1.5">
    {items.map((c) => <li key={c} dir="auto" className="px-2 py-0.5 rounded-sm bg-sunken text-[13px] text-ink-2">{c}</li>)}
  </ul>
) : null);

// מה המשרה מציעה לעומת היום (T64), בדף של כל משרה שיש לה את השדות. ניתוח ישן: לא מוצג כלום
const CareerFacts = ({ job }) => {
  const facts = careerFacts(job);
  if (!facts) return null;
  return (
    <section aria-labelledby="offer-h" className="flex flex-col gap-2.5" data-testid="career-facts">
      <h3 id="offer-h" className="text-[15px] font-bold">מה המשרה מציעה</h3>
      {facts.step && (
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1 leading-relaxed">
          <StepTag step={facts.step} />
          {facts.stepReason && <span className="text-ink-2 min-w-0" dir="auto">{facts.stepReason}</span>}
        </p>
      )}
      <SalaryLine salary={facts.salary} />
      <Conditions items={facts.conditions} />
    </section>
  );
};

export default CareerFacts;
