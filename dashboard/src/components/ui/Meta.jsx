import React from 'react';

// שורת מטא (חברה · זמן · אתר). כל פריט מבודד ב-<bdi>, כך ששם באנגלית ליד טקסט בעברית לא מערבב את הסדר,
// ואף נקודה מפרידה לא נשארת יתומה בקצה שורה. פריטים ריקים (null / '' / false) מדולגים.
// - ברירת מחדל: שורה אחת (עם truncate ב-className). הנקודה צמודה לפריט הקודם ברווח שלא נשבר.
// - wrap: השורה נשברת בין פריטים. כל פריט מביא את הנקודה שלו בריווח שבתחילתו, והריווח הזה של הפריט
//   הראשון בכל שורה נחתך (overflow-hidden + שוליים שליליים) - כך אין נקודה בתחילת שורה ולא בסופה.
export const MetaLine = ({ items, className = '', wrap = false }) => {
  const list = items.filter((x) => x !== null && x !== undefined && x !== false && x !== '');
  if (!list.length) return null;
  if (wrap) {
    return (
      <span className={`block overflow-hidden ${className}`}>
        <span className="flex flex-wrap items-center -ms-3">
          {list.map((item, i) => (
            // העטיפה יורשת RTL (ה-bdi עצמו יכול להיות LTR), כך שהנקודה תמיד בצד ה-start של הפריט
            <span key={i} className="min-w-0 flex items-center">
              <span aria-hidden className="w-3 shrink-0 text-center text-ink-3">·</span>
              <bdi className="min-w-0">{item}</bdi>
            </span>
          ))}
        </span>
      </span>
    );
  }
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
