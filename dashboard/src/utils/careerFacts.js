// מה המשרה מציעה לעומת היום (T62, השדות מ-T64): צעד בקריירה, שכר ותנאים. משמש את "נבחרות" ואת דף המשרה.
// לוגיקה טהורה בלי React - נבדקת ב-tests/js/discovery.test.mjs (מורץ מ-pytest).

const STEPS = { upgrade: 'שדרוג', parallel: 'מקבילה', step_down: 'ירידה' };

// null כש-unclear או חסר (ניתוח ישן): אין תג, ולא "לא ידוע"
export const careerStep = (step) => (STEPS[step] ? { key: step, label: STEPS[step] } : null);

// השכר הוא ציטוט מהמודעה בלבד. אין ציטוט = לא צוין, ולא מעריכים
export const NO_SALARY_TEXT = 'השכר לא צוין';

// לדף המשרה: null כשאין מה להראות (ניתוח בלי שכר, בלי תנאים ובלי צעד)
export const careerFacts = (job) => {
  const step = careerStep(job?.career_step);
  const salary = job?.salary_quote || null;
  const conditions = Array.isArray(job?.conditions) ? job.conditions.filter(Boolean) : [];
  if (!step && !salary && !conditions.length) return null;
  return { step, stepReason: step ? job.career_step_reason || null : null, salary, conditions };
};
