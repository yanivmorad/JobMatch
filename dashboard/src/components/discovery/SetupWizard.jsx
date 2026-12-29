import React, { useEffect, useRef, useState } from 'react';
import { ArrowLeft, Loader2, Radar } from 'lucide-react';
import Button from '../ui/Button';
import RolePicker from './RolePicker';
import PlacePicker from './PlacePicker';
import { AddCompany, CompanySuggestions } from './CompanyPicker';
import { TermsField } from './fields';
import { useCompanySelection } from '../../hooks/useCompanySelection';
import { BLOCKED_TEXT, addTerms, errorText, missingForRun, progressText } from '../../utils/discovery';

const STEPS = [
  { title: 'איזה תפקיד מעניין אותך?', text: 'אפשר לבחור כמה כיוונים, ולשנות אותם בכל זמן.' },
  { title: 'איפה?', text: 'משרה שהמיקום שלה לא ידוע תוצג בכל מקרה.' },
  { title: 'באילו חברות לחפש?', text: 'המערכת קוראת את לוח המשרות של כל חברה פעם ביום, ובוחרת מעט משרות.' },
];

// הפעלה ראשונה (T62): כיוונים, אזור, חברות, ואז "מצא משרות". כל בחירה נשמרת מיד, אז אפשר לצאת ולחזור
const SetupWizard = ({ overview, now, runError, onSave, onSuggest, onAddCompany, onRun, onDone, onProfile }) => {
  const [step, setStep] = useState(0);
  const [starting, setStarting] = useState(false);
  const headingRef = useRef(null);
  const selection = useCompanySelection(onAddCompany);
  const { settings, companies } = overview;
  const missing = missingForRun(overview);
  const tracked = companies.length;
  const last = step === STEPS.length - 1;
  const canFinish = missing !== 'no_terms' && (tracked > 0 || selection.selected.length > 0);

  // צעד חדש: הקורא מתחיל מהכותרת, גם אם הקודם נגלל
  const go = (next) => {
    setStep(next);
    window.scrollTo({ top: 0 });
    document.getElementById('main')?.scrollTo({ top: 0 });
  };
  const first = useRef(true);
  useEffect(() => {
    if (!first.current) headingRef.current?.focus({ preventScroll: true });
    first.current = false;
  }, [step]);

  const start = async () => {
    setStarting(true);
    const added = selection.selected.length ? await selection.addSelected() : 0;
    if (tracked + added > 0 && await onSave({ enabled: true }) && await onRun()) onDone();
    setStarting(false);
  };

  return (
    <div className="w-full max-w-3xl mx-auto px-7 max-sm:px-4 pt-6 max-sm:pt-4 flex-1 flex flex-col gap-5">
      <div className="flex flex-col gap-2">
        <div className="flex gap-1.5" aria-hidden>
          {STEPS.map((s, i) => <span key={s.title} className={`flex-1 h-1 rounded-full ${i <= step ? 'bg-accent' : 'bg-line'}`} />)}
        </div>
        <span className="text-xs font-semibold text-ink-2">שלב {step + 1} מתוך {STEPS.length}</span>
        <h2 ref={headingRef} tabIndex={-1} className="text-xl font-bold outline-none">{STEPS[step].title}</h2>
        <p className="text-ink-2 leading-relaxed">{STEPS[step].text}</p>
      </div>

      <div key={step} className="swap-in flex flex-col gap-6 pb-4">
        {step === 0 && (
          <>
            <RolePicker overview={overview} now={now} onSelect={(roles) => onSave({ roles })} onSuggest={onSuggest} onProfile={onProfile} />
            <TermsField
              label={overview.roles.length ? 'או מילים משלך' : 'או לכתוב לבד'}
              hint="מחפשים אותן בכותרת המשרה, בעברית ובאנגלית."
              placeholder="למשל Customer Success"
              items={settings.include}
              onAdd={(text) => onSave({ include: addTerms(settings.include, text) })}
              onRemove={(term) => onSave({ include: settings.include.filter((t) => t !== term) })}
            />
          </>
        )}
        {step === 1 && <PlacePicker settings={settings} onChange={onSave} />}
        {step === 2 && (
          <>
            {tracked > 0 && <p className="text-[13px] text-ink-2">{tracked === 1 ? 'חברה אחת כבר במעקב' : `${tracked} חברות כבר במעקב`}.</p>}
            <CompanySuggestions selection={selection} />
            <AddCompany onAdd={onAddCompany} />
          </>
        )}
      </div>

      <div className="sticky-actions mt-auto -mx-7 max-sm:-mx-4 px-7 max-sm:px-4 py-3 border-t border-line lg:bg-page flex flex-wrap items-center gap-2">
        {last ? (
          <Button variant="primary" onClick={start} disabled={!canFinish || starting} className="max-sm:flex-1 justify-center">
            {starting ? <Loader2 size={16} className="animate-spin" aria-hidden /> : <Radar size={16} aria-hidden />}
            {selection.progress ? progressText(selection.progress) : 'מצא משרות'}
          </Button>
        ) : (
          <Button variant="primary" onClick={() => go(step + 1)} disabled={step === 0 && missing === 'no_terms'} className="max-sm:flex-1 justify-center">
            הבא<ArrowLeft size={16} aria-hidden />
          </Button>
        )}
        {step > 0 && <Button variant="ghost" onClick={() => go(step - 1)} disabled={starting}>חזרה</Button>}
        <span className="basis-full sm:basis-0 sm:flex-1 text-[13px] text-ink-2 empty:hidden" aria-live="polite">
          {step === 0 && missing === 'no_terms' && 'צריך לבחור כיוון אחד לפחות, או לכתוב מילה.'}
          {last && missing === 'no_terms' && BLOCKED_TEXT.no_terms}
          {last && !starting && missing !== 'no_terms' && !canFinish && 'צריך לבחור חברה אחת לפחות.'}
          {last && !starting && runError && <span className="text-danger font-medium">{errorText(runError, now)}</span>}
        </span>
      </div>
    </div>
  );
};

export default SetupWizard;
