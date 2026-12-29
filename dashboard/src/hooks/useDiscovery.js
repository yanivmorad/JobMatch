import { useCallback, useEffect, useRef, useState } from 'react';
import { taskService } from '../services/taskService';
import { useToast } from './useToast';
import { discoveryError, errorText, withSettings } from '../utils/discovery';
import { describeError } from '../utils/errorLog';

const RUN_POLL_MS = 3000;

// "נבחרות" (T62): ההגדרות, החברות, מצב החיפוש והמשרות שנבחרו. חי כל עוד המסך או ההגדרות פתוחים.
// שינוי בהגדרות מוצג ונשמר מיד. השמירות יוצאות אחת אחרי השנייה, כך שהתשובה האחרונה היא תמיד האחרונה שנבחרה.
// onNewJobs: אחרי חיפוש שהסתיים, כדי לרענן את רשימת המשרות של הדשבורד
export const useDiscovery = ({ onNewJobs }) => {
  const toast = useToast();
  // status: loading / ready / error (error = מה להציג)
  const [overview, setOverview] = useState({ status: 'loading', data: null, error: null });
  const [picks, setPicks] = useState({ status: 'loading', items: [], error: null });
  const [runError, setRunError] = useState(null); // תשובת השרת ל"סרוק עכשיו"
  const edits = useRef(0); // שינויים מקומיים: תשובה שיצאה לפניהם לא דורסת אותם
  const saves = useRef({ chain: Promise.resolve(), pending: 0 });
  const onNewJobsRef = useRef(onNewJobs);
  useEffect(() => { onNewJobsRef.current = onNewJobs; });

  const patch = useCallback((update) => {
    edits.current += 1;
    setOverview((prev) => (prev.data ? { ...prev, data: update(prev.data) } : prev));
  }, []);

  const loadOverview = useCallback(async () => {
    const before = edits.current;
    try {
      const data = await taskService.getDiscovery();
      setOverview((prev) => {
        if (before === edits.current || !prev.data) return { status: 'ready', data, error: null };
        // שינוי מקומי בזמן הבקשה: לוקחים רק את מצב החיפוש
        const { last_run, next_run_at, running, blocked_by, selected_today } = data;
        return { ...prev, data: { ...prev.data, last_run, next_run_at, running, blocked_by, selected_today } };
      });
    } catch (err) {
      console.error('Discovery load failed', describeError(err));
      // רענון שנכשל: נשארים עם מה שמוצג
      setOverview((prev) => (prev.data ? prev : { status: 'error', data: null, error: discoveryError(err) }));
    }
  }, []);

  const loadPicks = useCallback(async () => {
    try {
      const items = await taskService.getDiscoveryPicks();
      setPicks({ status: 'ready', items, error: null });
    } catch (err) {
      console.error('Picks load failed', describeError(err));
      setPicks((prev) => (prev.status === 'ready' ? prev : { status: 'error', items: [], error: discoveryError(err) }));
    }
  }, []);

  useEffect(() => {
    loadOverview();
    loadPicks();
  }, [loadOverview, loadPicks]);

  const reload = () => {
    setOverview((prev) => (prev.data ? prev : { status: 'loading', data: null, error: null }));
    setPicks((prev) => (prev.status === 'ready' ? prev : { status: 'loading', items: [], error: null }));
    loadOverview();
    loadPicks();
  };

  // בזמן חיפוש: בודקים כל 3 שניות (לא כשהלשונית מוסתרת). כשהוא נגמר: המשרות החדשות
  const running = Boolean(overview.data?.running);
  useEffect(() => {
    if (!running) return undefined;
    const timer = setInterval(() => { if (!document.hidden) loadOverview(); }, RUN_POLL_MS);
    return () => clearInterval(timer);
  }, [running, loadOverview]);
  const wasRunning = useRef(false);
  useEffect(() => {
    if (wasRunning.current && !running) {
      loadPicks();
      onNewJobsRef.current?.();
    }
    wasRunning.current = running;
  }, [running, loadPicks]);

  // --- הגדרות ---
  const save = (changes) => {
    patch((data) => withSettings(data, changes));
    const queue = saves.current;
    queue.pending += 1;
    const done = queue.chain.then(async () => {
      try {
        const settings = await taskService.saveDiscoverySettings(changes);
        queue.pending -= 1;
        if (queue.pending === 0) {
          patch((data) => withSettings(data, settings)); // השרת מנקה כפולים וריקים: מציגים את מה שנשמר
          await loadOverview(); // מתי החיפוש הבא, ומה עוד חסר
        }
        return true;
      } catch (err) {
        console.error('Discovery settings failed', describeError(err));
        queue.pending -= 1;
        toast(errorText(discoveryError(err, 'השינוי לא נשמר. אפשר לנסות שוב.')), 'danger');
        await loadOverview();
        return false;
      }
    });
    queue.chain = done;
    return done;
  };

  // קריאה ל-AI, רק בלחיצה. מחזיר null או את השגיאה
  const suggestRoles = async () => {
    try {
      const { roles, roles_suggested_at } = await taskService.suggestDiscoveryRoles();
      patch((data) => ({ ...data, roles, roles_suggested_at }));
      return null;
    } catch (err) {
      console.error('Role suggestions failed', describeError(err));
      return discoveryError(err, 'ה-AI לא החזיר כיוונים. אפשר לנסות שוב.');
    }
  };

  // --- חברות ---
  // מחזיר null או את השגיאה. 409 = כבר במעקב
  const addCompany = async (url, name = null) => {
    try {
      const company = await taskService.addDiscoveryCompany(url, name);
      patch((data) => ({ ...data, companies: [...data.companies.filter((c) => c.id !== company.id), company] }));
      return null;
    } catch (err) {
      console.error('Add company failed', describeError(err));
      return discoveryError(err, 'החברה לא נוספה. אפשר לנסות שוב.');
    }
  };

  const setCompanyActive = async (company, active) => {
    const set = (value) => patch((data) => ({ ...data, companies: data.companies.map((c) => (c.id === company.id ? { ...c, active: value } : c)) }));
    set(active);
    try {
      await taskService.setDiscoveryCompanyActive(company.id, active);
      loadOverview();
    } catch (err) {
      console.error('Update company failed', describeError(err));
      set(!active);
      toast(discoveryError(err).message, 'danger');
    }
  };

  const removeCompany = async (company) => {
    try {
      await taskService.deleteDiscoveryCompany(company.id);
    } catch (err) {
      console.error('Delete company failed', describeError(err));
      if (err?.response?.status !== 404) { // 404: כבר הוסרה, וזה מה שרצינו
        toast(discoveryError(err).message, 'danger');
        return;
      }
    }
    patch((data) => ({ ...data, companies: data.companies.filter((c) => c.id !== company.id) }));
    loadOverview();
    loadPicks();
  };

  // --- "סרוק עכשיו" ---
  const run = async () => {
    setRunError(null);
    try {
      await taskService.runDiscovery();
      patch((data) => ({ ...data, running: true })); // הבדיקה הבאה, בעוד 3 שניות, תביא את המצב האמיתי
      return true;
    } catch (err) {
      console.error('Discovery run failed', describeError(err));
      setRunError(discoveryError(err, 'החיפוש לא התחיל. אפשר לנסות שוב.'));
      if (err?.response) loadOverview(); // 409: כבר רץ. 422: משהו חסר. המסך צריך להראות את זה
      return false;
    }
  };

  return {
    overview, picks, runError, reload,
    save, suggestRoles, addCompany, setCompanyActive, removeCompany, run,
  };
};
