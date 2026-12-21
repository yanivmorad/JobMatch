// כתובת הבסיס של /agent/v1 להעתקה ל-Manus. אותה לוגיקה כמו API_ORIGIN ב-taskService
// (VITE_API_URL, ובפיתוח השרת המקומי, אחרת המקור שממנו הדשבורד נטען).
export const agentApiBase = (env = import.meta.env, origin = (typeof window !== 'undefined' ? window.location.origin : '')) => {
  const apiOrigin = env.VITE_API_URL ?? (env.DEV ? 'http://localhost:8000' : origin);
  return `${String(apiOrigin).replace(/\/$/, '')}/agent/v1`;
};
