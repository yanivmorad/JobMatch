import { useCallback, useEffect, useMemo, useState } from 'react';
import { createJobRouter } from '../utils/jobRoute';

// המשרה הפתוחה (T28): id אחד לכל הדשבורד, מסונכרן עם #/job/<id> ועם כפתור back של הדפדפן
export const useOpenJob = () => {
  const router = useMemo(() => createJobRouter(window), []);
  const [openId, setOpenId] = useState(() => router.current());

  useEffect(() => {
    const sync = () => setOpenId(router.current());
    window.addEventListener('popstate', sync);
    window.addEventListener('hashchange', sync);
    return () => {
      window.removeEventListener('popstate', sync);
      window.removeEventListener('hashchange', sync);
    };
  }, [router]);

  const openJob = useCallback((job) => {
    if (job?.id === null || job?.id === undefined) return;
    router.open(job.id);
    setOpenId(job.id);
  }, [router]);

  const closeJob = useCallback(() => {
    router.close();
    setOpenId(null);
  }, [router]);

  return { openId, openJob, closeJob };
};
