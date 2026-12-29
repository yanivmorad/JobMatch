import React, { useId, useState } from 'react';
import { AlertCircle, Check, Loader2, Plus, RefreshCw } from 'lucide-react';
import Button from '../ui/Button';
import { inputCls } from './fields';

// הוספה בקישור ללוח המשרות של החברה, או לאחת המשרות שלה
export const AddCompany = ({ onAdd }) => {
  const [url, setUrl] = useState('');
  const [state, setState] = useState({ busy: false, error: null, added: false });
  const id = useId();
  const add = async (e) => {
    e.preventDefault();
    if (!url.trim()) return;
    setState({ busy: true, error: null, added: false });
    const error = await onAdd(url.trim());
    if (!error) setUrl('');
    setState({ busy: false, error: error?.message || null, added: !error });
  };
  return (
    <form onSubmit={add} className="flex flex-col gap-2">
      <label htmlFor={id} className="font-medium">הוספת חברה בקישור</label>
      <p id={`${id}-hint`} className="-mt-1.5 text-[13px] text-ink-2 leading-snug">דף המשרות של החברה, או קישור לאחת המשרות שלה.</p>
      <div className="flex gap-2">
        <input
          id={id}
          type="url"
          inputMode="url"
          value={url}
          onChange={(e) => { setUrl(e.target.value); setState({ busy: false, error: null, added: false }); }}
          placeholder="https://"
          aria-describedby={`${id}-hint ${id}-result`}
          aria-invalid={Boolean(state.error) || undefined}
          autoCapitalize="off"
          autoCorrect="off"
          className={`${inputCls} flex-1 text-start`}
          dir="ltr"
        />
        <Button type="submit" disabled={!url.trim() || state.busy}>
          {state.busy ? <Loader2 size={16} className="animate-spin" aria-hidden /> : <Plus size={16} aria-hidden />}{state.busy ? 'בודק…' : 'הוספה'}
        </Button>
      </div>
      <p id={`${id}-result`} aria-live="polite" className="text-[13px] font-medium empty:hidden">
        {state.error && <span className="text-danger flex items-start gap-1.5"><AlertCircle size={15} className="mt-0.5 shrink-0" aria-hidden />{state.error}</span>}
        {state.added && <span className="text-go flex items-center gap-1.5"><Check size={15} strokeWidth={2.6} aria-hidden />החברה נוספה למעקב</span>}
      </p>
    </form>
  );
};

const Row = ({ company, note, checked, error, disabled, onToggle }) => (
  <li>
    <button
      type="button"
      role="checkbox"
      aria-checked={checked}
      disabled={disabled}
      onClick={onToggle}
      className={`w-full min-h-11 text-start flex items-center gap-2.5 px-3 py-1.5 rounded-md disabled:opacity-60 ${checked ? 'bg-accent-soft' : 'hover:bg-hover'}`}
    >
      <span className={`size-5 shrink-0 rounded-sm inline-flex items-center justify-center ${checked ? 'bg-accent text-ink-inverse' : 'border border-line-strong bg-surface'}`} aria-hidden>
        {checked && <Check size={14} strokeWidth={3} />}
      </span>
      <span className="flex-1 min-w-0 leading-snug">
        <bdi className="font-medium">{company.name}</bdi>
        {note && <span className="text-[13px] text-ink-2"> · {note}</span>}
        {error && <span className="block text-[13px] text-danger">{error}</span>}
      </span>
    </button>
  </li>
);

const jobsNote = (c) => [
  c.jobs_count === 1 ? 'משרה אחת אצלך' : `${c.jobs_count} משרות אצלך`,
  c.applied && 'הגשת אליה',
  c.best_score !== null && `ציון עד ${c.best_score}`,
].filter(Boolean).join(', ');

const SHORT = 8; // רשימת ההתחלה ארוכה: בטלפון מתחילים ממעט

const Group = ({ title, companies, noteOf, selection }) => {
  const [all, setAll] = useState(false);
  const { selected, toggle, setMany, failures, progress } = selection;
  if (!companies.length) return null;
  const urls = companies.map((c) => c.url);
  const everySelected = urls.every((u) => selected.includes(u));
  const shown = all ? companies : companies.filter((c, i) => i < SHORT || selected.includes(c.url));
  const hidden = companies.length - shown.length;
  return (
    <div role="group" aria-label={title} className="flex flex-col gap-1">
      <div className="flex items-center gap-2">
        <h3 className="flex-1 text-[13px] font-bold">{title} · <span className="num">{companies.length}</span></h3>
        {companies.length > 1 && (
          <Button size="sm" variant="ghost" disabled={Boolean(progress)} onClick={() => setMany(urls, !everySelected)}>{everySelected ? 'ניקוי הבחירה' : 'בחירת כולן'}</Button>
        )}
      </div>
      <ul className="grid gap-x-3 gap-y-0.5 sm:grid-cols-2">
        {shown.map((c) => (
          <Row key={c.url} company={c} note={noteOf(c)} checked={selected.includes(c.url)} error={failures[c.url]} disabled={Boolean(progress)} onToggle={() => toggle(c.url)} />
        ))}
      </ul>
      {hidden > 0 && <Button size="sm" variant="ghost" className="self-start" onClick={() => setAll(true)}>{hidden === 1 ? 'עוד אחת' : `עוד ${hidden}`}</Button>}
    </div>
  );
};

// הצעות: חברות שכבר יש מהן משרות אצלך, ורשימת התחלה. selection מ-useCompanySelection
export const CompanySuggestions = ({ selection }) => {
  const { suggestions, retry } = selection;
  if (suggestions.status === 'loading') return <div className="skeleton h-40 rounded-lg" role="status" aria-label="טוען הצעות" />;
  if (suggestions.status === 'error') {
    return (
      <div role="alert" className="flex flex-wrap items-center gap-3 text-[13px] text-ink-2">
        {suggestions.error}<Button size="sm" onClick={retry}><RefreshCw size={14} aria-hidden />נסה שוב</Button>
      </div>
    );
  }
  if (!suggestions.from_jobs.length && !suggestions.starter.length) return <p className="text-[13px] text-ink-2">כל ההצעות כבר במעקב.</p>;
  return (
    <div className="flex flex-col gap-4">
      <Group title="מהמשרות שלך" companies={suggestions.from_jobs} noteOf={jobsNote} selection={selection} />
      <Group title="רשימת התחלה" companies={suggestions.starter} noteOf={(c) => c.note} selection={selection} />
    </div>
  );
};
