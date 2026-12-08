// דף המשרה (T28): איזו משרה פתוחה, ב-hash של הכתובת (#/job/<id>). בלי ספריית router:
// קישור ישיר עובד, וכפתור back של הדפדפן / מחוות חזרה בטלפון סוגרים את הדף וחוזרים למסך שממנו הגיעו.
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

// win = window (או מזויף בבדיקה). פתיחה ממסך מוסיפה רשומה אחת להיסטוריה, ומעבר בין משרות כשהדף
// כבר פתוח מחליף אותה - כך back אחד תמיד חוזר למסך. סגירה של קישור ישיר (בלי רשומה שלנו) לא יוצאת מהאפליקציה.
export const createJobRouter = (win) => {
  const base = () => `${win.location.pathname}${win.location.search}`;
  const current = () => parseJobHash(win.location.hash);
  return {
    current,
    open(id) {
      const url = `${base()}${jobHash(id)}`;
      if (current() !== null) win.history.replaceState(win.history.state, '', url);
      else win.history.pushState({ jobPage: true }, '', url);
    },
    close() {
      if (current() === null) return;
      if (win.history.state?.jobPage) win.history.back();
      else win.history.replaceState(null, '', base());
    },
  };
};
