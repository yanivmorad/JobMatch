import { useCallback, useEffect, useState } from 'react';
import { taskService } from '../services/taskService';
import { describeError } from '../utils/errorLog';

// סיכום ההגשות (T59). נטען מחדש כש-key משתנה (statsKey: שינוי שהשרת אישר). key = null: הרשימה עוד בטעינה.
// status: loading / ready / error. אחרי שגיאה הסיכום הקודם נשאר, והרשימה לא תלויה בו
export const useApplicationStats = (key) => {
  const [state, setState] = useState({ status: 'loading', stats: null });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (key === null) return undefined;
    let cancelled = false;
    taskService.getApplicationStats()
      .then((stats) => { if (!cancelled) setState({ status: 'ready', stats }); })
      .catch((err) => {
        console.error('Application stats failed', describeError(err));
        if (!cancelled) setState((prev) => ({ status: 'error', stats: prev.stats }));
      });
    return () => { cancelled = true; };
  }, [key, attempt]);

  const retry = useCallback(() => {
    setState((prev) => ({ ...prev, status: 'loading' }));
    setAttempt((n) => n + 1);
  }, []);

  return { ...state, retry };
};
