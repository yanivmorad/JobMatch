import { useCallback, useEffect, useState } from 'react';
import { taskService } from '../services/taskService';
import { detailsKey, loadJobDetails } from '../utils/jobDetails';

// פרטי המשרה המלאים (תיאור, הסבר ה-AI, סיכום) לפי id, כשפותחים משרה (T13: /results בלעדיהם).
// status: loading (אין עדיין פרטים למשרה הזו) / ready / gone (404: נמחקה ממקום אחר) / error.
// טעינה מחדש כשהשורה משתנה (detailsKey): בזמן הזה הפרטים הקודמים של אותה משרה נשארים, בלי הבהוב.
export const useJobDetails = (job) => {
  const id = job?.id;
  const key = detailsKey(job);
  const [state, setState] = useState({ id: null, status: 'loading', details: null });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (key === null) return undefined;
    let cancelled = false;
    loadJobDetails(taskService, id).then((res) => {
      if (cancelled) return;
      // שגיאה בטעינה חוזרת: נשארים עם הפרטים שכבר יש לאותה משרה
      setState((prev) => ({
        id,
        status: res.status,
        details: res.details ?? (prev.id === id ? prev.details : null),
      }));
    });
    return () => { cancelled = true; };
  }, [id, key, attempt]);

  // ניסיון חוזר (אחרי שגיאה): מיד 'loading', כדי שיהיה ברור שמשהו קורה
  const retry = useCallback(() => {
    setState((prev) => ({ ...prev, status: 'loading' }));
    setAttempt((n) => n + 1);
  }, []);

  if (key === null) return { status: 'ready', details: null, retry };
  if (state.id !== id) return { status: 'loading', details: null, retry };
  return { status: state.status, details: state.details, retry };
};
