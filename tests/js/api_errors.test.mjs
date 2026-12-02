// בדיקות לטיפול ב-404 בדשבורד (dashboard/src/utils/apiErrors.js).
// מורץ מ-pytest: tests/test_dashboard_api_errors.py (node --test).
// רקע (T22): השרת מחזיר 404 עם detail "Job not found" כשמשרה כבר לא קיימת (delete, action,
// application-status, manual-update, manual-content, retry). קודם הדשבורד הציג "בדוק שהשרת פועל"
// או "המחיקה נכשלה".
import { test } from 'node:test';
import assert from 'node:assert/strict';

// namespace import: פונקציה חסרה מכשילה רק את הבדיקות שלה, לא את כל הקובץ
import * as api from '../../dashboard/src/utils/apiErrors.js';

// שגיאה בצורה של axios: error.response.status + error.response.data
const httpError = (status, data = { detail: 'x' }) => Object.assign(
  new Error(`Request failed with status code ${status}`),
  { response: { status, data } },
);
// מה ש-_job_not_found ב-src/routes/jobs_routes.py מחזיר
const jobGone = () => httpError(404, { detail: 'Job not found' });
const networkError = () => Object.assign(new Error('Network Error'), { code: 'ERR_NETWORK' });

// --- isNotFound: רק ה-404 של "משרה לא קיימת" ---

test('404 "Job not found" from the server = the job is gone', () => {
  assert.equal(api.isNotFound(jobGone()), true);
  assert.equal(api.JOB_NOT_FOUND_DETAIL, 'Job not found');
});

test('a different 404 (wrong API URL, proxy, FastAPI "Not Found") is a normal error', () => {
  assert.equal(api.isNotFound(httpError(404, { detail: 'Not Found' })), false);
  assert.equal(api.isNotFound(httpError(404, '<html>404</html>')), false);
  assert.equal(api.isNotFound(httpError(404, undefined)), false);
});

test('other HTTP errors, network errors and junk are not "not found"', () => {
  for (const err of [httpError(500), httpError(422), httpError(409), httpError(401), networkError(), new Error('boom'), null, undefined, {}, 'oops']) {
    assert.equal(api.isNotFound(err), false, String(err?.message ?? err));
  }
});

// --- מחיקה: "משרה לא קיימת" = הצלחה ---

test('delete that succeeds -> "deleted"', async () => {
  let calls = 0;
  assert.equal(await api.deleteAllowingNotFound(async () => { calls += 1; }), 'deleted');
  assert.equal(calls, 1);
});

test('delete of a job that is already gone -> success, not an error', async () => {
  assert.equal(await api.deleteAllowingNotFound(async () => { throw jobGone(); }), 'already_gone');
});

test('delete that fails for real (500 / network / other 404) still throws', async () => {
  await assert.rejects(api.deleteAllowingNotFound(async () => { throw httpError(500); }), /500/);
  await assert.rejects(api.deleteAllowingNotFound(async () => { throw networkError(); }), /Network Error/);
  await assert.rejects(api.deleteAllowingNotFound(async () => { throw httpError(404, { detail: 'Not Found' }); }), /404/);
});

// --- שאר הפעולות: הודעה ברורה כשהמשרה לא קיימת, ההודעה הרגילה לכל השאר ---

test('job gone on an action -> "the job no longer exists", not "check the server"', () => {
  const msg = api.actionErrorMessage(jobGone(), 'העדכון נכשל. בדוק שהשרת פועל ונסה שוב.');
  assert.equal(msg, api.JOB_GONE_MESSAGE);
  assert.match(msg, /המשרה כבר לא קיימת/);
  assert.doesNotMatch(msg, /בדוק שהשרת/);
});

test('500 / network error / other 404 on an action -> the existing fallback message', () => {
  const fallback = 'העדכון נכשל. בדוק שהשרת פועל ונסה שוב.';
  assert.equal(api.actionErrorMessage(httpError(500), fallback), fallback);
  assert.equal(api.actionErrorMessage(networkError(), fallback), fallback);
  assert.equal(api.actionErrorMessage(httpError(404, { detail: 'Not Found' }), fallback), fallback);
});

// --- תיקון ידני (manual-content): משרה שנמחקה = אין מה לתקן, הדיאלוג נסגר ---

test('manual fix of a job that is gone counts as done (closes the dialog)', () => {
  assert.equal(api.resultAfterError(jobGone(), { goneIsDone: true }), true);
});

test('manual fix that failed for any other reason keeps the dialog open', () => {
  for (const err of [httpError(500), networkError(), httpError(404, { detail: 'Not Found' })]) {
    assert.equal(api.resultAfterError(err, { goneIsDone: true }), false, err.message);
  }
});

test('actions without goneIsDone report failure even when the job is gone', () => {
  assert.equal(api.resultAfterError(jobGone()), false);
});

// --- סריקה מחדש (rescanJob: הפונקציה ש-handleRescan ב-useJobActions קורא לה) ---

// taskService מזויף: רושם את הקריאות ומחזיר / זורק מה שהבדיקה קבעה
const fakeService = ({ onDelete = async () => ({}), onAdd = async () => ({ added: 1, skipped: 0, skipped_urls: [] }) } = {}) => {
  const calls = [];
  return {
    calls,
    deleteJob: async (url) => { calls.push(['delete', url]); return onDelete(url); },
    addJobUrls: async (urls) => { calls.push(['add', urls]); return onAdd(urls); },
  };
};
const URL = 'https://jobs.example.com/123';

test('rescan: delete then add, and the link is queued', async () => {
  const svc = fakeService();
  assert.equal(await api.rescanJob(svc, URL), 'queued');
  assert.deepEqual(svc.calls, [['delete', URL], ['add', [URL]]]);
});

test('rescan: job already gone on delete -> still adds and queues', async () => {
  const svc = fakeService({ onDelete: async () => { throw jobGone(); } });
  assert.equal(await api.rescanJob(svc, URL), 'queued');
  assert.deepEqual(svc.calls.map((c) => c[0]), ['delete', 'add']);
});

test('rescan: delete 404 but the job lives on under its resolved URL (409 on add) -> not a success', async () => {
  // המחיקה לפי url בלבד, בדיקת הכפילות לפי url או source_url (קישור מקוצר / HireMeTech שפוענח)
  const svc = fakeService({
    onDelete: async () => { throw jobGone(); },
    onAdd: async () => { throw httpError(409, { detail: { url: URL, date: '01/12/2026' } }); },
  });
  assert.equal(await api.rescanJob(svc, URL), 'still_exists');
});

test('rescan: add answers 200 with added: 0 and the link in skipped_urls -> not a success', async () => {
  const svc = fakeService({
    onDelete: async () => { throw jobGone(); },
    onAdd: async () => ({ added: 0, skipped: 1, skipped_urls: [{ url: URL, id: 7, date: '01/12/2026' }] }),
  });
  assert.equal(await api.rescanJob(svc, URL), 'still_exists');
});

test('rescan: a real failure on delete (500) stops before the add', async () => {
  const svc = fakeService({ onDelete: async () => { throw httpError(500); } });
  await assert.rejects(api.rescanJob(svc, URL), /500/);
  assert.deepEqual(svc.calls.map((c) => c[0]), ['delete']);
});

test('rescan: a real failure on add (500) is thrown, not reported as "still exists"', async () => {
  const svc = fakeService({ onAdd: async () => { throw httpError(500); } });
  await assert.rejects(api.rescanJob(svc, URL), /500/);
});

test('rescanWasQueued reads the /jobs/url answer', () => {
  assert.equal(api.rescanWasQueued({ added: 1, skipped_urls: [] }, URL), true);
  assert.equal(api.rescanWasQueued({ added: 0, skipped_urls: [] }, URL), false);
  assert.equal(api.rescanWasQueued({ added: 1, skipped_urls: [{ url: URL }] }, URL), false);
  assert.equal(api.rescanWasQueued(null, URL), false);
  assert.equal(api.rescanWasQueued({}, URL), false);
});

test('the "still exists" message says the job was not rescanned', () => {
  assert.match(api.JOB_STILL_EXISTS_MESSAGE, /עדיין קיימת/);
  assert.match(api.JOB_STILL_EXISTS_MESSAGE, /לא נסרקה מחדש/);
});
