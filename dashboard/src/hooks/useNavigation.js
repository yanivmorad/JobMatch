import { useCallback, useEffect, useMemo, useState } from 'react';
import { createNavRouter } from '../utils/navRoute';

// הניווט של הדשבורד (T30): המסך הפעיל והמשרה הפתוחה, מסונכרנים עם ה-hash ועם כפתור "חזור" של הטלפון.
// המודל (push / replace / back) ב-utils/navRoute.js.
export const useNavigation = () => {
  const router = useMemo(() => createNavRouter(window), []);
  // init מסדר את ההיסטוריה בטעינה (קישור ישיר: הבית מתחת). אידמפוטנטי, אז StrictMode לא מכפיל רשומות
  const [route, setRoute] = useState(() => router.init());

  useEffect(() => {
    const sync = () => setRoute(router.onPop());
    window.addEventListener('popstate', sync);
    window.addEventListener('hashchange', sync);
    return () => {
      window.removeEventListener('popstate', sync);
      window.removeEventListener('hashchange', sync);
    };
  }, [router]);

  const navigate = useCallback((tab) => setRoute(router.navigate(tab)), [router]);

  const openJob = useCallback((job) => {
    if (job?.id === null || job?.id === undefined) return;
    setRoute(router.open(job.id));
  }, [router]);

  // "חזרה" / X בדף המשרה: בדיוק כמו back (history.back כשיש לאן)
  const closeJob = useCallback(() => setRoute(router.close()), [router]);

  return { activeTab: route.tab, openId: route.jobId, navigate, openJob, closeJob };
};
