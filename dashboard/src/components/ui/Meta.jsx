import React from 'react';

// שורת מטא (חברה · זמן · אתר). כל פריט מבודד ב-<bdi>, כך ששם באנגלית ליד טקסט בעברית לא מערבב את הסדר.
// הנקודה המפרידה צמודה לסוף הפריט הקודם ברווח שלא נשבר, והשבירה רק אחריה: אף פעם לא "· נוסף" בתחילת שורה.
// פריטים ריקים (null / '' / false) מדולגים. className קובע אם השורה נחתכת (truncate) או נשברת.
export const MetaLine = ({ items, className = '' }) => {
  const list = items.filter((x) => x !== null && x !== undefined && x !== false && x !== '');
  if (!list.length) return null;
  return (
    <span className={className}>
      {list.map((item, i) => (
        <React.Fragment key={i}>
          <bdi>{item}</bdi>
          {i < list.length - 1 && <><span aria-hidden className="text-ink-3">{' ·'}</span>{' '}</>}
        </React.Fragment>
      ))}
    </span>
  );
};

export default MetaLine;
