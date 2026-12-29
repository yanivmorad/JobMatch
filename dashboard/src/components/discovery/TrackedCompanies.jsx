import React from 'react';
import { Pause, Play, Trash2 } from 'lucide-react';
import Button from '../ui/Button';
import { useConfirm } from '../../hooks/useConfirm';
import { relativeTime } from '../../utils/jobView';

const PLATFORMS = {
  greenhouse: 'Greenhouse', lever: 'Lever', ashby: 'Ashby', smartrecruiters: 'SmartRecruiters', comeet: 'Comeet', workday: 'Workday',
};

const openText = (n) => (n === 0 ? 'אין משרות פתוחות' : n === 1 ? 'משרה פתוחה אחת' : `${n} משרות פתוחות`);

const matchText = (n) => (n === 0 ? 'אין מתאימות' : n === 1 ? 'אחת מתאימה' : `${n} מתאימות`);

const scanText = (c, now) => {
  if (!c.last_ok_at && c.open_count === null) return 'עוד לא נקרא';
  return [
    c.open_count !== null && openText(c.open_count),
    c.open_count > 0 && c.matched_count !== null && matchText(c.matched_count),
    c.last_ok_at && `נקרא ${relativeTime(c.last_ok_at, now)}`,
  ].filter(Boolean).join(', ');
};

// החברות שבמעקב: מה יצא מהסריקה האחרונה, השהיה והסרה
const TrackedCompanies = ({ companies, now, onSetActive, onRemove }) => {
  const [confirm, confirmEl] = useConfirm();
  const remove = async (company) => {
    const ok = await confirm({
      title: `להסיר את ${company.name} מהמעקב?`,
      body: 'משרות שמחכות להחלטה שלך נשארות. אפשר להוסיף אותה שוב.',
      confirmLabel: 'הסרה',
      danger: true,
    });
    if (ok) onRemove(company);
  };
  if (!companies.length) return <p className="text-[13px] text-ink-2">אין עדיין חברות במעקב.</p>;
  return (
    <>
      {confirmEl}
      <ul className="rounded-[10px] shadow-[0_0_0_1px_var(--line)] overflow-hidden">
        {companies.map((c) => (
          <li key={c.id} className="flex items-center gap-2 ps-3.5 pe-2 py-2 border-t border-line first:border-t-0">
            <span className="flex-1 min-w-0 text-[13px] leading-snug">
              <span className="flex flex-wrap items-baseline gap-x-2">
                <bdi className={`text-sm font-semibold ${c.active ? '' : 'text-ink-2'}`}>{c.name}</bdi>
                <span className="text-xs text-ink-3" dir="ltr">{PLATFORMS[c.platform] || c.platform}</span>
                {!c.active && <span className="text-xs font-semibold text-ink-2">מושהית</span>}
              </span>
              {c.last_error && <span className="block text-danger">{c.last_error}</span>}
              {(!c.last_error || c.last_ok_at) && <span className="block text-ink-2">{scanText(c, now)}</span>}
            </span>
            <Button variant="ghost" size="iconSm" onClick={() => onSetActive(c, !c.active)} aria-label={`${c.active ? 'השהיה' : 'הפעלה'} של ${c.name}`} title={c.active ? 'השהיה' : 'הפעלה'}>
              {c.active ? <Pause size={16} aria-hidden /> : <Play size={16} aria-hidden />}
            </Button>
            <Button variant="ghost" size="iconSm" onClick={() => remove(c)} aria-label={`הסרת ${c.name}`} title="הסרה">
              <Trash2 size={16} aria-hidden />
            </Button>
          </li>
        ))}
      </ul>
    </>
  );
};

export default TrackedCompanies;
