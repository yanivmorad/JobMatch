import { useEffect } from 'react';

// מקלדת הטלפון (T29): ב-iOS וב-Chrome לאנדרואיד המקלדת מקטינה רק את ה-visual viewport, ו-100dvh
// ו-position: fixed/sticky נשארים מתחתיה. כאן מודדים כמה מהמסך היא מכסה ושמים את זה ב-CSS:
// --keyboard-inset על <html>, ו-data-keyboard="open" כשהיא פתוחה. tokens.css מזיז לפי זה את
// --sticky-bottom, ופס הפעולות (.sticky-actions) עולה מעל המקלדת.

// מתחת לזה זה לא מקלדת (סרגל הכתובת של הדפדפן שמתכווץ, זום קטן)
const KEYBOARD_MIN_PX = 120;

export const keyboardInset = (layoutHeight, viewport) => {
  if (!viewport) return 0;
  // זום ביד (pinch) מקטין את ה-visual viewport בלי מקלדת
  if (viewport.scale && viewport.scale > 1.01) return 0;
  const inset = Math.round(layoutHeight - viewport.height - viewport.offsetTop);
  return inset >= KEYBOARD_MIN_PX ? inset : 0;
};

export const useKeyboardInset = () => {
  useEffect(() => {
    const vv = window.visualViewport;
    if (!vv) return undefined;
    const root = document.documentElement;
    let frame = 0;
    const update = () => {
      frame = 0;
      const inset = keyboardInset(window.innerHeight, vv);
      root.style.setProperty('--keyboard-inset', `${inset}px`);
      if (inset > 0) root.dataset.keyboard = 'open';
      else delete root.dataset.keyboard;
    };
    const schedule = () => {
      if (!frame) frame = requestAnimationFrame(update);
    };
    update();
    vv.addEventListener('resize', schedule);
    vv.addEventListener('scroll', schedule);
    return () => {
      if (frame) cancelAnimationFrame(frame);
      vv.removeEventListener('resize', schedule);
      vv.removeEventListener('scroll', schedule);
      root.style.removeProperty('--keyboard-inset');
      delete root.dataset.keyboard;
    };
  }, []);
};
