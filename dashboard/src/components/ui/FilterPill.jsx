import React from 'react';

// כפתור סינון מעוגל (ארכיון, הגשות): תווית ומונה. 44px במגע
const FilterPill = ({ active, onClick, label, count }) => (
  <button
    type="button"
    aria-pressed={active}
    onClick={onClick}
    className={`h-8 touch:h-11 px-3.5 touch:px-4 shrink-0 rounded-full text-[13px] whitespace-nowrap transition-[scale] duration-100 active:scale-[0.96] ${active ? 'bg-ink text-ink-inverse font-semibold' : 'bg-surface border border-line-strong hover:bg-hover'}`}
  >
    {label} · <span className="num">{count}</span>
  </button>
);

// שורת סינונים שנגללת לצדדים במסך צר. הריווח מסביב משאיר מקום למסגרת הפוקוס
export const FilterBar = ({ label, children }) => (
  <div role="group" aria-label={label} className="flex gap-1.5 touch:gap-2 overflow-x-auto -mx-1 px-1 -mt-1 pt-1 pb-1">
    {children}
  </div>
);

export default FilterPill;
