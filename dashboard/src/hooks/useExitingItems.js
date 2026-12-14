import { useEffect, useState } from 'react';

// B3 (T36): שורה שיורדת מרשימה (החלטה, החזרה ללוח, קידום שלב) לא נעלמת בבת אחת.
// השורה שירדה נשארת עוד EXIT_MS במקומה, מסומנת exiting, וה-CSS (.row-exit ב-index.css)
// מעמעם ומקפל אותה. רק תצוגה: הנתונים עצמם כבר בלי השורה, ואין בה פעולות (inert).
// resetKey: כשהוא משתנה (למשל מעבר בין סינונים) השורות מתחלפות מיד, בלי אנימציה.
export const EXIT_MS = 220;

const prefersReducedMotion = () => (
  typeof window !== 'undefined' && Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)').matches)
);

// items: הרשימה הנוכחית. מחזיר [{ item, key, exiting }] עם השורות שיוצאות במקום שבו היו
export const useExitingItems = (items, keyOf, resetKey = null) => {
  const keys = items.map(keyOf);
  const signature = keys.join('\u0001');
  const [prev, setPrev] = useState({ signature, items, resetKey });
  const [ghosts, setGhosts] = useState([]);

  // עדכון לפי הרינדור הקודם (התבנית של React ל"מידע מרינדור קודם"), רק כשהמפתחות השתנו
  if (prev.signature !== signature || prev.resetKey !== resetKey) {
    const present = new Set(keys);
    const animate = prev.resetKey === resetKey && !prefersReducedMotion();
    const removed = [];
    if (animate) {
      let anchor = null; // השורה הקודמת ששרדה: היוצאת מוצגת מיד אחריה
      for (const item of prev.items) {
        const key = keyOf(item);
        if (present.has(key)) anchor = key;
        else removed.push({ item, key, after: anchor });
      }
    }
    setPrev({ signature, items, resetKey });
    setGhosts((g) => (animate ? [...g.filter((x) => !present.has(x.key) && !removed.some((r) => r.key === x.key)), ...removed] : []));
  }

  useEffect(() => {
    if (!ghosts.length) return undefined;
    const timer = setTimeout(() => setGhosts([]), EXIT_MS);
    return () => clearTimeout(timer);
  }, [ghosts]);

  const live = new Set(keys);
  const out = items.map((item, i) => ({ item, key: keys[i], exiting: false }));
  for (const g of ghosts) {
    if (live.has(g.key)) continue; // חזרה (למשל "ביטול"): השורה כבר כאן
    const at = g.after === null ? -1 : out.findIndex((e) => e.key === g.after);
    out.splice(at + 1, 0, { item: g.item, key: g.key, exiting: true });
  }
  return out;
};
