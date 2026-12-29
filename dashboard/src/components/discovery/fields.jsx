import React, { useId, useState } from 'react';
import { Check, Plus, X } from 'lucide-react';
import Button from '../ui/Button';
import { MAX_TERM_CHARS } from '../../utils/discovery';

export const inputCls = 'min-w-0 h-10 touch:h-11 rounded-md border border-line-strong bg-surface px-3 text-sm focus:outline-2 focus:outline-accent focus:outline-offset-1';

// מתג הפעלה. onChange(value)
export const Switch = ({ checked, onChange, label, hint }) => {
  const hintId = useId();
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-describedby={hint ? hintId : undefined}
      onClick={() => onChange(!checked)}
      className="w-full min-h-11 flex items-center gap-3 text-start rounded-md"
    >
      <span className="flex-1 min-w-0">
        <span className="block font-medium">{label}</span>
        {hint && <span id={hintId} className="block text-[13px] text-ink-2 leading-snug">{hint}</span>}
      </span>
      <span className={`shrink-0 w-11 h-6 p-0.5 rounded-full transition-colors ${checked ? 'bg-accent' : 'bg-line-strong'}`} aria-hidden>
        <span className={`block size-5 rounded-full bg-surface transition-[margin] ${checked ? 'ms-5' : ''}`} />
      </span>
    </button>
  );
};

// כפתור בחירה (אזור): מסומן ב-וי ולא רק בצבע
export const Choice = ({ checked, onClick, children }) => (
  <button
    type="button"
    aria-pressed={checked}
    onClick={onClick}
    className={`h-9 touch:h-11 px-3.5 inline-flex items-center gap-1.5 rounded-full text-sm whitespace-nowrap active:scale-[0.97] transition-[scale] duration-100 ${checked ? 'bg-ink text-ink-inverse font-semibold' : 'bg-surface border border-line-strong hover:bg-hover'}`}
  >
    {checked && <Check size={14} strokeWidth={3} aria-hidden />}{children}
  </button>
);

// רשימת ביטויים: מה שנוסף מוצג כתגיות עם הסרה. onAdd(text) / onRemove(item)
export const TermsField = ({ label, hint, placeholder, items, onAdd, onRemove }) => {
  const [text, setText] = useState('');
  const id = useId();
  const add = (e) => {
    e.preventDefault();
    if (!text.trim()) return;
    onAdd(text);
    setText('');
  };
  return (
    <form onSubmit={add} className="flex flex-col gap-2">
      <label htmlFor={id} className="font-medium">{label}</label>
      {hint && <p id={`${id}-hint`} className="-mt-1.5 text-[13px] text-ink-2 leading-snug">{hint}</p>}
      <div className="flex gap-2">
        <input
          id={id}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder={placeholder}
          maxLength={MAX_TERM_CHARS * 5}
          aria-describedby={hint ? `${id}-hint` : undefined}
          enterKeyHint="done"
          className={`${inputCls} flex-1`}
          dir={text ? 'auto' : undefined} // ריק: שהדוגמה תוצג מימין
        />
        <Button type="submit" disabled={!text.trim()}><Plus size={16} aria-hidden />הוספה</Button>
      </div>
      {items.length > 0 && (
        <ul className="flex flex-wrap gap-1.5 touch:gap-2">
          {items.map((item) => (
            <li key={item} className="inline-flex items-center max-w-full ps-3 rounded-md bg-sunken text-sm">
              <bdi className="min-w-0 truncate">{item}</bdi>
              <button type="button" onClick={() => onRemove(item)} aria-label={`הסרה: ${item}`} className="shrink-0 size-8 touch:size-11 inline-flex items-center justify-center rounded-md text-ink-2 hover:text-ink hover:bg-hover">
                <X size={14} aria-hidden />
              </button>
            </li>
          ))}
        </ul>
      )}
    </form>
  );
};
