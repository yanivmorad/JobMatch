import React from 'react';
import { Loader2, Minus, Plus } from 'lucide-react';
import Button from '../ui/Button';
import RolePicker from './RolePicker';
import PlacePicker from './PlacePicker';
import TrackedCompanies from './TrackedCompanies';
import { AddCompany, CompanySuggestions } from './CompanyPicker';
import { Switch, TermsField } from './fields';
import { useCompanySelection } from '../../hooks/useCompanySelection';
import { BLOCKED_TEXT, MAX_DAILY, addTerms, progressText } from '../../utils/discovery';

const Section = ({ id, title, hint, children }) => (
  <section aria-labelledby={id} className="bg-surface rounded-lg shadow-[0_0_0_1px_var(--line)] p-5 max-sm:p-4 flex flex-col gap-4">
    <div>
      <h2 id={id} className="text-[15px] font-bold">{title}</h2>
      {hint && <p className="text-[13px] text-ink-2 leading-snug">{hint}</p>}
    </div>
    {children}
  </section>
);

const DailyLimit = ({ value, onChange }) => (
  <div className="flex items-center gap-3 min-h-11" role="group" aria-label="כמה משרות ביום">
    <span className="flex-1 min-w-0">
      <span className="block font-medium">כמה משרות ביום</span>
      <span className="block text-[13px] text-ink-2 leading-snug">כל משרה שנבחרת עוברת ניתוח מלא, ומשתמשת במכסת ה-AI.</span>
    </span>
    <Button size="iconSm" onClick={() => onChange(value - 1)} disabled={value <= 1} aria-label="פחות"><Minus size={16} aria-hidden /></Button>
    <output className="num w-6 text-center text-lg font-semibold" aria-live="polite">{value}</output>
    <Button size="iconSm" onClick={() => onChange(value + 1)} disabled={value >= MAX_DAILY} aria-label="יותר"><Plus size={16} aria-hidden /></Button>
  </div>
);

// הגדרות החיפוש (T62), מסך משנה של "נבחרות". כל שינוי נשמר מיד, בלי כפתור שמירה
const DiscoverySettings = ({ overview, now, onSave, onSuggest, onAddCompany, onSetActive, onRemoveCompany, onProfile }) => {
  const { settings, companies, max_companies: max, blocked_by: blocked } = overview;
  const selection = useCompanySelection(onAddCompany);
  const { selected, progress } = selection;
  const terms = (key) => ({
    items: settings[key],
    onAdd: (text) => onSave({ [key]: addTerms(settings[key], text) }),
    onRemove: (term) => onSave({ [key]: settings[key].filter((t) => t !== term) }),
  });

  return (
    <div className="w-full max-w-5xl px-7 max-sm:px-4 py-5 max-sm:py-4 flex flex-col gap-4">
      <Section id="ds-on" title="החיפוש" hint="כל שינוי כאן נשמר מיד, ומשפיע מהחיפוש הבא.">
        <Switch checked={settings.enabled} onChange={(enabled) => onSave({ enabled })} label="חיפוש אוטומטי פעם ביום" hint="רץ רק כשהשרת ער." />
        {settings.enabled && blocked && blocked !== 'disabled' && <p className="text-[13px] font-medium text-warn">{BLOCKED_TEXT[blocked]}</p>}
        <DailyLimit value={settings.daily_limit} onChange={(daily_limit) => onSave({ daily_limit })} />
      </Section>

      <Section id="ds-roles" title="כיווני תפקיד" hint="מחפשים את כל הכיוונים שמסומנים. ה-AI מציע אותם לפי קורות החיים.">
        <RolePicker overview={overview} now={now} onSelect={(roles) => onSave({ roles })} onSuggest={onSuggest} onProfile={onProfile} />
      </Section>

      <Section id="ds-terms" title="מילים בכותרת המשרה">
        <TermsField label="לחפש גם" hint="בנוסף לכיוונים שבחרת. אפשר כמה, עם פסיק." placeholder="למשל Customer Success" {...terms('include')} />
        <TermsField label="לא להציג" hint="משרה עם אחת מהמילים האלה בכותרת לא תיבחר." placeholder="למשל Intern" {...terms('exclude')} />
      </Section>

      <Section id="ds-place" title="אזורים">
        <PlacePicker settings={settings} onChange={onSave} />
      </Section>

      <Section id="ds-companies" title={`חברות במעקב · ${companies.length}`} hint={`אפשר עד ${max}. לוח שלא נקרא כמה ימים ברצף: כדאי להסיר ולהוסיף מחדש בקישור עדכני.`}>
        <TrackedCompanies companies={companies} now={now} onSetActive={onSetActive} onRemove={onRemoveCompany} />
        <AddCompany onAdd={onAddCompany} />
        <CompanySuggestions selection={selection} />
        {(selected.length > 0 || progress) && (
          <Button variant="primary" onClick={selection.addSelected} disabled={Boolean(progress)} className="self-start max-sm:self-stretch justify-center">
            {progress && <Loader2 size={16} className="animate-spin" aria-hidden />}
            {progress ? progressText(progress) : selected.length === 1 ? 'הוספת חברה אחת' : `הוספת ${selected.length} חברות`}
          </Button>
        )}
      </Section>
    </div>
  );
};

export default DiscoverySettings;
