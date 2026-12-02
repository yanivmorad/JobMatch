// בדיקות למסך הפרופיל (dashboard/src/components/screens/profileSave.js).
// מורץ מ-pytest: tests/test_dashboard_profile.py (node --test).
// רקע (T10, ביקורת 1): "שמירה" שמרה את שני השדות בכל לחיצה, ולכן "עודכן לאחרונה" זז גם בשדה שלא נערך.
// הזמן מוצג תמיד בשעון ישראל, ותאריך שלא מתפרש לא מוצג כ"לא נשמר עדיין".
import { test } from 'node:test';
import assert from 'node:assert/strict';

import * as profile from '../../dashboard/src/components/screens/profileSave.js';

const okSaver = (iso, calls, key) => async (content) => {
  calls.push([key, content]);
  return { message: 'ok', updated_at: iso };
};
const failingSaver = (calls, key) => async (content) => {
  calls.push([key, content]);
  throw new Error('Network Error');
};

// --- saveDirtyFields: רק שדה שנערך נשמר ---

test('only the edited field is saved, and only its updated_at changes', async () => {
  const calls = [];
  const result = await profile.saveDirtyFields(
    { resume: 'קו״ח חדשים', context: 'הקשר ללא שינוי' },
    { resume: true, context: false },
    { resume: okSaver('2026-12-02T08:00:00Z', calls, 'resume'), context: okSaver('X', calls, 'context') },
  );
  assert.deepEqual(calls, [['resume', 'קו״ח חדשים']]);
  assert.deepEqual(result.saved, { resume: 'קו״ח חדשים' });
  assert.deepEqual(result.updatedAt, { resume: '2026-12-02T08:00:00Z' });
  assert.deepEqual(result.failed, []);
});

test('both fields edited: both are saved', async () => {
  const calls = [];
  const result = await profile.saveDirtyFields(
    { resume: 'a', context: 'b' },
    { resume: true, context: true },
    { resume: okSaver('2026-12-02T08:00:00Z', calls, 'resume'), context: okSaver('2026-12-02T08:00:01Z', calls, 'context') },
  );
  assert.equal(calls.length, 2);
  assert.deepEqual(result.updatedAt, { resume: '2026-12-02T08:00:00Z', context: '2026-12-02T08:00:01Z' });
  assert.deepEqual(result.failed, []);
});

test('partial failure: the field that saved keeps its new time, the failed one stays unsaved', async () => {
  const calls = [];
  const result = await profile.saveDirtyFields(
    { resume: 'a', context: 'b' },
    { resume: true, context: true },
    { resume: okSaver('2026-12-02T08:00:00Z', calls, 'resume'), context: failingSaver(calls, 'context') },
  );
  assert.deepEqual(result.saved, { resume: 'a' });
  assert.deepEqual(result.updatedAt, { resume: '2026-12-02T08:00:00Z' });
  assert.deepEqual(result.failed, ['context']);
});

test('a save response without updated_at (older server) gives null, not undefined', async () => {
  const result = await profile.saveDirtyFields(
    { resume: 'a', context: 'b' },
    { resume: true, context: false },
    { resume: async () => ({ message: 'ok' }), context: async () => ({}) },
  );
  assert.deepEqual(result.updatedAt, { resume: null });
});

// --- formatUpdatedAt: שעון ישראל, ותאריך לא תקין = כלום ---

test('formats in Israel time (winter, UTC+2)', () => {
  assert.equal(profile.formatUpdatedAt('2026-12-02T05:56:36.100995Z'), '2.12.2026, 7:56');
});

test('formats in Israel time (summer, UTC+3)', () => {
  assert.equal(profile.formatUpdatedAt('2026-07-01T05:00:00Z'), '1.7.2026, 8:00');
});

test('microseconds are trimmed to milliseconds before parsing', () => {
  assert.equal(profile.normalizeIso('2026-12-02T05:56:36.100995Z'), '2026-12-02T05:56:36.100Z');
  assert.equal(profile.normalizeIso('2026-12-02T05:56:36.100995+00:00'), '2026-12-02T05:56:36.100+00:00');
  assert.equal(profile.normalizeIso('2026-12-02T05:56:36Z'), '2026-12-02T05:56:36Z');
});

test('missing or unparsable updated_at gives null (the screen decides what to show)', () => {
  assert.equal(profile.formatUpdatedAt(null), null);
  assert.equal(profile.formatUpdatedAt(undefined), null);
  assert.equal(profile.formatUpdatedAt('not a date'), null);
});
