// טקסט ארוך במסך הקליטה (T29): הדבקה של עשרות הודעות וואטסאפ עם עשרות קישורים.
// לוגיקה טהורה (נבדקת ב-tests/js/intake_text.test.mjs).

// המגבלה של השרת: RawTextSubmission.text ב-src/models/job_models.py (max_length). מעבר לזה 422.
export const MAX_RAW_TEXT_CHARS = 200_000;
// מכאן מציגים אזהרה שמתקרבים למגבלה
const NEAR_LIMIT_RATIO = 0.9;
// מכאן מציגים את המגבלה עצמה ליד המונה ("/ 200,000"). מתחת לזה רק "140 תווים" (T31a)
const SHOW_MAX_RATIO = 0.8;

// ספירה חיה בצד הדפדפן, לפני שהשרת מחזיר את הזיהוי המלא. קישורים ייחודיים (הודעה שהועברה פעמיים
// נספרת פעם אחת), בלי סימני פיסוק בסוף. השרת (link_extractor) קובע מה מהם משרה.
const LINK_RE = /\b(?:https?:\/\/|www\.)[^\s<>"'`]+/gi;
const TRAILING_PUNCT = /[.,;:!?)\]}'"״׳]+$/;

export const countLinks = (text) => {
  if (!text) return 0;
  const seen = new Set();
  for (const match of text.matchAll(LINK_RE)) {
    seen.add(match[0].replace(TRAILING_PUNCT, '').toLowerCase());
  }
  return seen.size;
};

export const textLimit = (length) => {
  const showMax = length > MAX_RAW_TEXT_CHARS * SHOW_MAX_RATIO;
  if (length > MAX_RAW_TEXT_CHARS) return { over: true, near: false, showMax };
  return { over: false, near: length >= MAX_RAW_TEXT_CHARS * NEAR_LIMIT_RATIO, showMax };
};

// התצוגה המקדימה (/jobs/extract-links) רק לטקסט שהשרת יקבל
export const shouldPreview = (text) => Boolean(text && text.trim()) && !textLimit(text.length).over;

// debounce שגדל עם הטקסט: טקסט קצר מתעדכן מהר, הדבקה ארוכה לא נשלחת שוב על כל עצירה קצרה
export const previewDelay = (length) => {
  if (length < 5_000) return 300;
  if (length < 30_000) return 600;
  return 1000;
};

export const formatCount = (n) => n.toLocaleString('en-US');
