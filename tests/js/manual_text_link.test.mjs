// T26: שדה "קישור למשרה (לא חובה)" בטאב "טקסט של משרה" (dashboard/src/utils/manualTextErrors.js).
// 409 = הקישור כבר קיים, 422 = קישור לא תקין. בשניהם הטקסט נשאר, ו-409 לא נכנס לזרימת ה-rescan.
import { test } from 'node:test';
import assert from 'node:assert/strict';

import * as m from '../../dashboard/src/utils/manualTextErrors.js';

const httpError = (status, data = { detail: 'x' }) => Object.assign(
  new Error(`Request failed with status code ${status}`),
  { response: { status, data } },
);

test('409 on manual text with a link = "already exists" message', () => {
  const err = httpError(409, { detail: { message: 'dup', url: 'https://a.com/j' } });
  assert.equal(m.manualTextErrorMessage(err, true), 'משרה עם הקישור הזה כבר קיימת');
});

test('422 on manual text with a link = "invalid link" message', () => {
  assert.equal(m.manualTextErrorMessage(httpError(422, { detail: [] }), true), 'הקישור לא תקין');
});

test('without a link, or other errors, there is no special message', () => {
  assert.equal(m.manualTextErrorMessage(httpError(409), false), null);
  assert.equal(m.manualTextErrorMessage(httpError(422), false), null);
  for (const err of [httpError(500), httpError(404), new Error('Network Error'), null, undefined]) {
    assert.equal(m.manualTextErrorMessage(err, true), null);
  }
});
