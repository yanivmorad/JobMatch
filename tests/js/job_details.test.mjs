// בדיקות לטעינת פרטי משרה לפי id (dashboard/src/utils/jobDetails.js).
// מורץ מ-pytest: tests/test_dashboard_job_details.py (node --test).
// רקע (T13, F14): /results לא מחזיר יותר את התיאור המלא ואת הטקסטים הארוכים של ה-AI. מסך הפרטים
// טוען אותם ב-GET /api/jobs/{id} כשפותחים משרה, ומטפל ב-404 (המשרה נמחקה ממקום אחר).
import { test } from 'node:test';
import assert from 'node:assert/strict';

// namespace import: פונקציה חסרה מכשילה רק את הבדיקות שלה, לא את כל הקובץ
import * as jd from '../../dashboard/src/utils/jobDetails.js';

const httpError = (status, data = { detail: 'x' }) => Object.assign(
  new Error(`Request failed with status code ${status}`),
  { response: { status, data } },
);
const jobGone = () => httpError(404, { detail: 'Job not found' });

// שירות מזויף בצורה של taskService: רושם את ה-id שביקשו
const fakeService = (impl) => {
  const calls = [];
  return { calls, getJob: async (id) => { calls.push(id); return impl(id); } };
};

const listJob = {
  id: 7, url: 'https://jobs.example.com/7', status: 'COMPLETED', updated_at: '2026-12-01T10:00:00+00:00',
  application_status: 'applied', suitability_score: 80,
};
const fullJob = {
  ...listJob, application_status: 'pending',
  full_description: 'תיאור מלא', formatted_message: 'הסבר', job_summary_hebrew: 'סיכום',
};

// --- הטעינה: לפי id, ו-404 = המשרה לא קיימת ---

test('details are loaded by the job id', async () => {
  const service = fakeService(async () => fullJob);
  const res = await jd.loadJobDetails(service, 7);
  assert.deepEqual(service.calls, [7]);
  assert.equal(res.status, 'ready');
  assert.equal(res.details.full_description, 'תיאור מלא');
});

test('404 "Job not found" -> gone, not an error', async () => {
  const res = await jd.loadJobDetails(fakeService(async () => { throw jobGone(); }), 7);
  assert.deepEqual(res, { status: 'gone', details: null });
});

test('other failures (500, network, a different 404) -> error, never thrown', async () => {
  for (const err of [httpError(500), httpError(404, { detail: 'Not Found' }), new Error('Network Error')]) {
    const res = await jd.loadJobDetails(fakeService(async () => { throw err; }), 7);
    assert.deepEqual(res, { status: 'error', details: null }, err.message);
  }
});

// --- מתי טוענים מחדש: משרה אחרת, או שהשורה השתנתה (updated_at) ---

test('the reload key follows the id and updated_at', () => {
  const k = jd.detailsKey(listJob);
  assert.ok(k);
  assert.equal(jd.detailsKey({ ...listJob }), k);
  assert.notEqual(jd.detailsKey({ ...listJob, updated_at: '2026-12-01T10:05:00+00:00' }), k);
  assert.notEqual(jd.detailsKey({ ...listJob, id: 8 }), k);
});

test('a job without an id has nothing to load', () => {
  assert.equal(jd.detailsKey({ url: 'x' }), null);
  assert.equal(jd.detailsKey(null), null);
});

// --- המיזוג: השדות הכבדים מהפרטים, וכל השאר מהרשימה (שמתעדכנת מיד אחרי פעולה) ---

test('merge adds the heavy fields and keeps the list values', () => {
  const merged = jd.mergeJobDetails(listJob, fullJob);
  assert.equal(merged.full_description, 'תיאור מלא');
  assert.equal(merged.formatted_message, 'הסבר');
  assert.equal(merged.job_summary_hebrew, 'סיכום');
  assert.equal(merged.application_status, 'applied'); // מהרשימה, לא מהפרטים
});

test('details of another job are never merged', () => {
  assert.deepEqual(jd.mergeJobDetails(listJob, { ...fullJob, id: 8 }), listJob);
  assert.deepEqual(jd.mergeJobDetails(listJob, null), listJob);
});

test('the fields that /results omits are listed', () => {
  for (const f of ['full_description', 'formatted_message', 'job_summary_hebrew']) {
    assert.ok(jd.DETAIL_FIELDS.includes(f), f);
  }
});
