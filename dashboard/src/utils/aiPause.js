// נוסח באנר ההשהיה של ה-AI לפי ai.reason מה-snapshot (pause_reason ב-src/workers/rate_limiter.py).
// רק מכסה יומית מדווחת ככזו; עומס (503), 429 רגעי, סיבה חסרה או לא מוכרת - נוסח ניטרלי.
const isDailyQuota = (reason) =>
  reason === 'Gemini daily quota exhausted' || Boolean(reason?.startsWith('GEMINI_RPD='));

export const aiPauseText = (reason, waiting) => {
  const cause = isDailyQuota(reason)
    ? 'המכסה היומית של Gemini (תוכנית חינמית) נוצלה.'
    : 'שירות ה-AI עמוס כרגע.';
  return `${cause} ${waiting} משרות ממתינות ויימשכו אוטומטית. שום משרה לא אבדה.`;
};
