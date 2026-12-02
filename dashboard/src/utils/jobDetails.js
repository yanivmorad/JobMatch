// פרטי משרה מלאים, נטענים לפי id כשפותחים משרה (T13). בלי React ובלי axios, כדי שייבדק ב-Node
// (tests/js/job_details.test.mjs).
//
// /results (הרשימה) קל: בלי התיאור המלא ובלי הטקסטים הארוכים של ה-AI (get_all_jobs ב-
// src/db/jobs_repository.py). מסך הפרטים טוען אותם ב-GET /api/jobs/{id}.
import { isNotFound } from './apiErrors.js';

// השדות שהרשימה לא מחזירה, ורק מסך הפרטים מציג
export const DETAIL_FIELDS = ['full_description', 'formatted_message', 'job_summary_hebrew'];

// מתי לטעון מחדש: משרה אחרת, או שהשורה השתנתה (updated_at מתעדכן בכל שינוי, בטריגר ב-DB).
// משרה בלי id (לא אמור לקרות ב-/results) - אין מה לטעון.
export const detailsKey = (job) => (
  job?.id === null || job?.id === undefined ? null : `${job.id}:${job.updated_at ?? ''}`
);

// service: אובייקט עם getJob(id) (taskService בדשבורד, מזויף בבדיקות). לא זורק:
// ready + details, gone (404 "Job not found": המשרה נמחקה ממקום אחר), או error (רשת / 500).
export const loadJobDetails = async (service, id) => {
  try {
    return { status: 'ready', details: await service.getJob(id) };
  } catch (error) {
    return { status: isNotFound(error) ? 'gone' : 'error', details: null };
  }
};

// השדות הכבדים מהפרטים, וכל השאר מהרשימה: היא מתעדכנת מיד אחרי פעולה (סטטוס הגשה, ארכוב),
// והפרטים נטענו לפני כן. פרטים של משרה אחרת לא מתמזגים.
export const mergeJobDetails = (job, details) => (
  details && job && details.id === job.id ? { ...details, ...job } : job
);
