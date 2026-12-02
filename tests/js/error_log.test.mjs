// בדיקות לתיאור שגיאה ללוג (dashboard/src/utils/errorLog.js).
// מורץ מ-pytest: tests/test_dashboard_error_logging.py (node --test).
// רקע (T23): console.error(..., err) בקומפוננטות הדפיס את אובייקט השגיאה של axios כמו שהוא, כולל
// config.data (גוף הבקשה: טקסט משרה, קורות חיים, הקשר אישי) ו-config.headers (Authorization עם הטוקן).
// describeError מחזיר מחרוזת קצרה: method, נתיב בלי query, status או network, ו-detail קצר מהשרת.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { inspect } from 'node:util';

// namespace import: פונקציה חסרה מכשילה רק את הבדיקות שלה, לא את כל הקובץ
import * as log from '../../dashboard/src/utils/errorLog.js';
import * as profile from '../../dashboard/src/components/screens/profileSave.js';

const SECRET_BODY = 'SECRET-RESUME-TEXT';
const SECRET_TOKEN = 'SECRET-TOKEN-123';
const SECRET_URL = 'secret-job.example';
const SECRETS = [SECRET_BODY, SECRET_TOKEN, SECRET_URL, 'Authorization', 'Bearer'];

// שגיאה בצורה של AxiosError: config (כולל data ו-headers), request, ולפעמים response
const axiosError = ({ method = 'post', url = '/profile/resume', status, data } = {}) => {
  const config = {
    method,
    url,
    baseURL: '/api',
    data: JSON.stringify({ content: SECRET_BODY }),
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${SECRET_TOKEN}` },
    params: { url: `https://${SECRET_URL}/job/1` },
  };
  const err = Object.assign(
    new Error(status ? `Request failed with status code ${status}` : 'Network Error'),
    {
      name: 'AxiosError',
      isAxiosError: true,
      code: status ? 'ERR_BAD_RESPONSE' : 'ERR_NETWORK',
      config,
      request: { _header: `Authorization: Bearer ${SECRET_TOKEN}`, body: config.data },
    },
  );
  if (status) err.response = { status, data, config, headers: {}, request: err.request };
  return err;
};

const assertNoSecrets = (text) => {
  for (const s of SECRETS) assert.ok(!text.includes(s), `leaked "${s}": ${text}`);
};

// --- describeError: שגיאת axios ---

test('axios error with a body and a token -> method, path and status, nothing secret', () => {
  const out = log.describeError(axiosError({ status: 500, data: { detail: 'Internal error' } }));
  assert.equal(typeof out, 'string');
  assert.match(out, /POST/);
  assert.match(out, /\/profile\/resume/);
  assert.match(out, /500/);
  assertNoSecrets(out);
});

test('a short string detail from the server is included', () => {
  const out = log.describeError(axiosError({ method: 'delete', url: '/jobs', status: 404, data: { detail: 'Job not found' } }));
  assert.match(out, /DELETE/);
  assert.match(out, /\/jobs/);
  assert.match(out, /404/);
  assert.match(out, /Job not found/);
  assertNoSecrets(out);
});

test('the query string of the url is dropped (job links travel there)', () => {
  const out = log.describeError(axiosError({ method: 'post', url: `/jobs/retry?url=https://${SECRET_URL}/x#frag`, status: 500 }));
  assert.match(out, /\/jobs\/retry/);
  assert.ok(!out.includes('?'), out);
  assert.ok(!out.includes('#frag'), out);
  assertNoSecrets(out);
});

test('no response -> "network"', () => {
  const out = log.describeError(axiosError({ method: 'get', url: '/results' }));
  assert.match(out, /GET/);
  assert.match(out, /\/results/);
  assert.match(out, /network/);
  assertNoSecrets(out);
});

test('a 422 detail (FastAPI echoes the input) is not included', () => {
  const data = { detail: [{ loc: ['body', 'content'], msg: 'too long', input: SECRET_BODY }] };
  const out = log.describeError(axiosError({ status: 422, data }));
  assert.match(out, /422/);
  assertNoSecrets(out);
});

test('a long string detail is not included', () => {
  const long = `${SECRET_BODY} ${'x'.repeat(400)}`;
  const out = log.describeError(axiosError({ status: 500, data: { detail: long } }));
  assert.match(out, /500/);
  assertNoSecrets(out);
  assert.ok(out.length < 200, out);
});

test('an HTML / text body is not included', () => {
  const out = log.describeError(axiosError({ status: 502, data: `<html>${SECRET_BODY}</html>` }));
  assert.match(out, /502/);
  assertNoSecrets(out);
});

test('missing method / url do not throw', () => {
  const err = axiosError({ status: 500 });
  delete err.config.method;
  delete err.config.url;
  const out = log.describeError(err);
  assert.equal(typeof out, 'string');
  assert.match(out, /500/);
  assertNoSecrets(out);
});

// --- describeError: שגיאה שאינה של axios ---

test('a plain Error -> its message only', () => {
  const err = Object.assign(new Error('boom'), { stillExists: true, restoreDuplicates: [{ url: SECRET_URL }] });
  assert.equal(log.describeError(err), 'boom');
});

test('junk values do not throw and do not dump objects', () => {
  for (const v of [null, undefined, {}, 'oops', 42, { data: SECRET_BODY }]) {
    const out = log.describeError(v);
    assert.equal(typeof out, 'string', String(v));
    assert.ok(out.length > 0, String(v));
    assertNoSecrets(out);
  }
});

// --- שימוש אמיתי: profileSave מדפיס שגיאת שמירה בלי גוף הבקשה ובלי הטוקן ---

test('saveDirtyFields logs a failed save without the request body or token', async () => {
  const printed = [];
  const original = console.error;
  console.error = (...args) => { printed.push(args.map((a) => (typeof a === 'string' ? a : inspect(a, { depth: 10 }))).join(' ')); };
  try {
    const result = await profile.saveDirtyFields(
      { resume: SECRET_BODY, context: 'c' },
      { resume: true, context: false },
      { resume: async () => { throw axiosError({ status: 500 }); }, context: async () => ({}) },
    );
    assert.deepEqual(result.failed, ['resume']);
  } finally {
    console.error = original;
  }
  assert.equal(printed.length, 1, printed.join('\n'));
  assert.match(printed[0], /resume/);
  assert.match(printed[0], /500/);
  assertNoSecrets(printed[0]);
});
