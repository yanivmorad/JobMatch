// דף המשרה (T28): איזו משרה פתוחה, ב-hash של הכתובת (#/job/<id>), ואילו פעולות הדף מציג.
// ההיסטוריה (push / replace / back) ב-utils/navRoute.js (T30).
// לוגיקה טהורה בלי React - נבדקת ב-tests/js/job_route.test.mjs (מורץ מ-pytest).

const JOB_HASH = /^#\/job\/(\d+)\/?$/;

export const parseJobHash = (hash) => {
  const m = JOB_HASH.exec(hash || '');
  return m ? Number(m[1]) : null;
};

export const jobHash = (id) => `#/job/${id}`;

export const findJob = (jobs, id) => (id === null || id === undefined ? null : jobs.find((j) => j.id === id) || null);

// אילו פעולות דף המשרה מציג: review (החלטה) / applied (מעקב הגשה) / archive (החזרה ללוח)
export const jobContext = (job) => {
  if (job.is_archived) return 'archive';
  return !job.application_status || job.application_status === 'pending' ? 'review' : 'applied';
};
