import { useCallback, useEffect, useState } from 'react';
import { taskService } from '../services/taskService';
import { discoveryError } from '../utils/discovery';
import { describeError } from '../utils/errorLog';

// הצעות לחברות (T62) עם בחירה מרובה. ההוספה אחת אחרי השנייה: השרת קורא כל לוח, וזה לוקח כמה שניות.
// חברה שלא נוספה נשארת מסומנת, עם הסיבה, והשאר ממשיכות
export const useCompanySelection = (addCompany) => {
  const [suggestions, setSuggestions] = useState({ status: 'loading', from_jobs: [], starter: [], error: null });
  const [selected, setSelected] = useState([]); // url
  const [failures, setFailures] = useState({}); // url -> הודעה
  const [progress, setProgress] = useState(null); // { done, total } בזמן הוספה

  const fetchSuggestions = useCallback(() => taskService.getDiscoverySuggestions()
    .then((data) => setSuggestions({ status: 'ready', error: null, ...data }))
    .catch((err) => {
      console.error('Company suggestions failed', describeError(err));
      setSuggestions({ status: 'error', from_jobs: [], starter: [], error: discoveryError(err).message });
    }), []);
  useEffect(() => { fetchSuggestions(); }, [fetchSuggestions]);

  const retry = () => {
    setSuggestions((prev) => ({ ...prev, status: 'loading' }));
    fetchSuggestions();
  };
  const toggle = (url) => setSelected((prev) => (prev.includes(url) ? prev.filter((u) => u !== url) : [...prev, url]));
  const setMany = (urls, on) => setSelected((prev) => [...prev.filter((u) => !urls.includes(u)), ...(on ? urls : [])]);

  // מחזיר כמה נוספו (או כבר היו במעקב)
  const addSelected = async () => {
    const all = [...suggestions.from_jobs, ...suggestions.starter].filter((c) => selected.includes(c.url));
    const failed = {};
    const added = [];
    setFailures({});
    setProgress({ done: 0, total: all.length });
    for (const [i, company] of all.entries()) {
      const error = await addCompany(company.url, company.name);
      if (error && error.status !== 409) failed[company.url] = error.message;
      else added.push(company.url);
      setProgress({ done: i + 1, total: all.length });
    }
    const rest = (list) => list.filter((c) => !added.includes(c.url));
    setSuggestions((prev) => ({ ...prev, from_jobs: rest(prev.from_jobs), starter: rest(prev.starter) }));
    setSelected(Object.keys(failed));
    setFailures(failed);
    setProgress(null);
    return added.length;
  };

  return { suggestions, retry, selected, toggle, setMany, failures, progress, addSelected };
};
