// בדיקות לטיפול ב-404 בדשבורד (dashboard/src/utils/apiErrors.js).
// מורץ מ-pytest: tests/test_dashboard_api_errors.py (node --test).
// רקע (T22): השרת מחזיר 404 כשמשרה כבר לא קיימת (delete, action, application-status,
// manual-update, manual-content, retry). קודם הדשבורד הציג "בדוק שהשרת פועל" או "המחיקה נכשלה".
import { test } from 'node:test';
import assert from 'node:assert/strict';

import {
  actionErrorMessage,
  deleteAllowingNotFound,
  isNotFound,
  JOB_GONE_MESSAGE,
} from '../../dashboard/src/utils/apiErrors.js';

// שגיאה בצורה של axios: error.response.status
const httpError = (status) => Object.assign(new Error(`Request failed with status code ${status}`), { response: { status, data: { detail: 'x' } } });
const networkError = () => Object.assign(new Error('Network Error'), { code: 'ERR_NETWORK' });

// --- isNotFound ---

test('404 from the server is "not found"', () => {
  assert.equal(isNotFound(httpError(404)), true);
});

test('other HTTP errors, network errors and junk are not "not found"', () => {
  for (const err of [httpError(500), httpError(422), httpError(409), httpError(401), networkError(), new Error('boom'), null, undefined, {}, 'oops']) {
    assert.equal(isNotFound(err), false, String(err?.message ?? err));
  }
});

// --- מחיקה: 404 = המשרה כבר לא קיימת = הצלחה ---

test('delete that succeeds -> "deleted"', async () => {
  let calls = 0;
  assert.equal(await deleteAllowingNotFound(async () => { calls += 1; }), 'deleted');
  assert.equal(calls, 1);
});

test('delete of a job that is already gone (404) -> success, not an error', async () => {
  assert.equal(await deleteAllowingNotFound(async () => { throw httpError(404); }), 'already_gone');
});

test('delete that fails for real (500 / network) still throws', async () => {
  await assert.rejects(deleteAllowingNotFound(async () => { throw httpError(500); }), /500/);
  await assert.rejects(deleteAllowingNotFound(async () => { throw networkError(); }), /Network Error/);
});

test('rescan = delete then add: a 404 on delete does not stop the add', async () => {
  // כמו handleRescan ב-useJobActions
  const steps = [];
  await deleteAllowingNotFound(async () => { steps.push('delete'); throw httpError(404); });
  steps.push('add');
  assert.deepEqual(steps, ['delete', 'add']);
});

// --- שאר הפעולות: הודעה ברורה על 404, ההודעה הרגילה לכל השאר ---

test('404 on an action -> "the job no longer exists", not "check the server"', () => {
  const msg = actionErrorMessage(httpError(404), 'העדכון נכשל. בדוק שהשרת פועל ונסה שוב.');
  assert.equal(msg, JOB_GONE_MESSAGE);
  assert.match(msg, /המשרה כבר לא קיימת/);
  assert.doesNotMatch(msg, /בדוק שהשרת/);
});

test('500 / network error on an action -> the existing fallback message', () => {
  const fallback = 'העדכון נכשל. בדוק שהשרת פועל ונסה שוב.';
  assert.equal(actionErrorMessage(httpError(500), fallback), fallback);
  assert.equal(actionErrorMessage(networkError(), fallback), fallback);
});
