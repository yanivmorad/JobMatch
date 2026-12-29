import React, { useState } from 'react';
import { AlertCircle, Check, Loader2, Sparkles } from 'lucide-react';
import Button from '../ui/Button';
import { ROLE_TIERS, errorText } from '../../utils/discovery';
import { relativeTime } from '../../utils/jobView';

const RoleRow = ({ role, onToggle }) => {
  const tier = ROLE_TIERS[role.tier] || ROLE_TIERS.adjacent;
  return (
    <li>
      <button
        type="button"
        role="checkbox"
        aria-checked={role.selected}
        onClick={onToggle}
        className={`w-full text-start flex gap-3 p-3.5 rounded-[10px] ${role.selected ? 'bg-accent-soft shadow-[0_0_0_1px_var(--accent)]' : 'bg-surface shadow-[0_0_0_1px_var(--line)] hover:bg-hover'}`}
      >
        <span className={`mt-0.5 size-5 shrink-0 rounded-sm inline-flex items-center justify-center ${role.selected ? 'bg-accent text-ink-inverse' : 'border border-line-strong bg-surface'}`} aria-hidden>
          {role.selected && <Check size={14} strokeWidth={3} />}
        </span>
        <span className="flex-1 min-w-0 flex flex-col gap-1 text-[13px] leading-snug">
          <span className="flex flex-wrap items-baseline gap-x-3">
            <span className="flex-1 basis-40 text-sm font-semibold"><bdi>{role.title}</bdi></span>
            <span className="whitespace-nowrap text-ink-2">סיכוי לראיון <strong className="num text-ink font-semibold">{role.chance}%</strong></span>
          </span>
          <span className="text-ink-2"><strong className="font-semibold text-ink">{tier.label}</strong> · {role.why || tier.hint}</span>
          {role.evidence && <span className="text-ink-2">מקורות החיים: <q dir="auto">{role.evidence}</q></span>}
          {role.gap && <span className="text-warn">פער: <bdi>{role.gap}</bdi></span>}
        </span>
      </button>
    </li>
  );
};

// כיווני תפקיד מקורות החיים. ההצעה היא קריאה ל-AI, ולכן רק בלחיצה, ואומרים את זה לפני
const RolePicker = ({ overview, now, onSelect, onSuggest, onProfile }) => {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const { roles, roles_suggested_at: at, settings } = overview;

  const suggest = async () => {
    setBusy(true);
    setError(null);
    setError(await onSuggest());
    setBusy(false);
  };
  const toggle = (title) => onSelect(settings.roles.includes(title) ? settings.roles.filter((t) => t !== title) : [...settings.roles, title]);

  return (
    <div className="flex flex-col gap-3">
      {roles.length > 0 && (
        <ul aria-label="כיווני תפקיד" className="grid gap-2 xl:grid-cols-2">
          {roles.map((r) => <RoleRow key={r.title} role={r} onToggle={() => toggle(r.title)} />)}
        </ul>
      )}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <Button variant={roles.length ? 'secondary' : 'accent'} onClick={suggest} disabled={busy}>
          {busy ? <Loader2 size={16} className="animate-spin" aria-hidden /> : <Sparkles size={16} aria-hidden />}
          {busy ? 'קורא את קורות החיים…' : roles.length ? 'הצע מחדש לפי קורות החיים' : 'הצע לפי קורות החיים'}
        </Button>
        <p className="flex-1 basis-56 text-[13px] text-ink-2 leading-snug" aria-live="polite">
          {busy ? 'זה יכול לקחת עד כמה דקות. אפשר להישאר כאן.' : `לחיצה משתמשת במכסת ה-AI היומית.${at ? ` ההצעות האחרונות: ${relativeTime(at, now)}.` : ''}`}
        </p>
      </div>
      {error && (
        <div role="alert" className="flex flex-wrap items-center gap-x-3 gap-y-2 text-[13px] text-danger font-medium">
          <span className="flex items-start gap-1.5"><AlertCircle size={15} className="mt-0.5 shrink-0" aria-hidden />{errorText(error, now)}</span>
          {error.status === 422 && <Button size="sm" onClick={onProfile}>לפרופיל</Button>}
        </div>
      )}
    </div>
  );
};

export default RolePicker;
