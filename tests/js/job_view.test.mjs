// T31a: משרה נקראת במבט אחד בטלפון.
// - relativeTime: זמן יחסי בעברית לכל הדשבורד (רשימות, דף משרה, ארכיון) במקום "8.12" שלא ברור אם הוא יום.חודש.
// - verdictChip: הצ'יפ בשורת רשימה (להגיש / לבדוק / לא להגיש) לפי verdictOf.
// - decisionPrimary: איזה כפתור בולט בדף המשרה: "הגשתי" למשרה מומלצת, "לא רלוונטי" ללא מומלצת.
// מורץ מ-pytest: tests/test_dashboard_job_view.py (node --test).
import { test } from 'node:test';
import assert from 'node:assert/strict';

import { decisionPrimary, isStaleApplication, relativeTime, verdictChip } from '../../dashboard/src/utils/jobView.js';

// "עכשיו" קבוע בשעון המקומי: 9.12.2026 בשעה 12:00
const NOW = new Date(2026, 11, 9, 12, 0, 0).getTime();
const ago = (ms) => new Date(NOW - ms).toISOString();
const MIN = 60_000;
const HOUR = 60 * MIN;
const DAY = 24 * HOUR;

test('relativeTime: seconds and minutes', () => {
  assert.equal(relativeTime(ago(10_000), NOW), 'עכשיו');
  assert.equal(relativeTime(ago(MIN), NOW), 'לפני דקה');
  assert.equal(relativeTime(ago(3 * MIN), NOW), 'לפני 3 דק׳');
});

test('relativeTime: hours, with the Hebrew dual for two', () => {
  assert.equal(relativeTime(ago(HOUR), NOW), 'לפני שעה');
  assert.equal(relativeTime(ago(2 * HOUR), NOW), 'לפני שעתיים');
  assert.equal(relativeTime(ago(5 * HOUR), NOW), 'לפני 5 שעות');
});

test('relativeTime: yesterday, two days and up to a week', () => {
  assert.equal(relativeTime(ago(DAY), NOW), 'אתמול');
  assert.equal(relativeTime(ago(2 * DAY), NOW), 'לפני יומיים');
  assert.equal(relativeTime(ago(5 * DAY), NOW), 'לפני 5 ימים');
  assert.equal(relativeTime(ago(6 * DAY), NOW), 'לפני 6 ימים');
});

test('relativeTime: a week and older shows a Hebrew date, not "8.12"', () => {
  const lastWeek = new Date(2026, 11, 1, 9, 0).toISOString();
  assert.equal(relativeTime(lastWeek, NOW), '1 בדצמ׳');
  assert.doesNotMatch(relativeTime(lastWeek, NOW), /^\d+\.\d+/);
  // שנה אחרת: עם השנה
  const lastYear = new Date(2025, 11, 8, 9, 0).toISOString();
  assert.equal(relativeTime(lastYear, NOW), '8 בדצמ׳ 2025');
});

test('relativeTime: empty, invalid and future dates', () => {
  assert.equal(relativeTime(null, NOW), '');
  assert.equal(relativeTime('not a date', NOW), '');
  // שעון של השרת מקדים קצת: לא "לפני -3 דק׳"
  assert.equal(relativeTime(new Date(NOW + 3 * MIN).toISOString(), NOW), 'עכשיו');
});

test('verdictChip: apply / check / do not apply, from verdictOf', () => {
  assert.deepEqual(verdictChip({ recommendation: 'להגיש' }), { kind: 'yes', label: 'להגיש' });
  assert.deepEqual(verdictChip({ recommendation: 'לא להגיש' }), { kind: 'no', label: 'לא להגיש' });
  assert.deepEqual(verdictChip({ recommendation: '' }), { kind: 'check', label: 'לבדוק' });
  assert.deepEqual(verdictChip({}), { kind: 'check', label: 'לבדוק' });
  // ערך לא מוכר מה-AI לא מוצג כמו שהוא
  assert.deepEqual(verdictChip({ recommendation: 'אולי' }), { kind: 'check', label: 'לבדוק' });
});

test('decisionPrimary: recommended -> "applied" is the main button', () => {
  assert.equal(decisionPrimary({ recommendation: 'להגיש', suitability_score: 82 }), 'applied');
  // מומלצת גם עם ציון חלקי: ההמלצה קובעת
  assert.equal(decisionPrimary({ recommendation: 'להגיש', suitability_score: 55 }), 'applied');
});

test('decisionPrimary: not recommended -> "not relevant" is the main button', () => {
  assert.equal(decisionPrimary({ recommendation: 'לא להגיש', suitability_score: 40 }), 'not_relevant');
  assert.equal(decisionPrimary({ recommendation: 'לא להגיש', suitability_score: 75 }), 'not_relevant');
});

test('decisionPrimary: no recommendation -> by score band, none for a partial match', () => {
  assert.equal(decisionPrimary({ suitability_score: 80 }), 'applied');
  assert.equal(decisionPrimary({ suitability_score: 30 }), 'not_relevant');
  assert.equal(decisionPrimary({ suitability_score: 60 }), null);
  assert.equal(decisionPrimary({ recommendation: 'אולי' }), null);
});

// T34: הגשה שלא התעדכנה 14 יום
test('isStaleApplication: 13 no, 14 yes, other stage no, applied_at missing falls back to updated_at', () => {
  const a = (status, applied, updated) => ({ application_status: status, applied_at: applied && ago(applied), updated_at: updated && ago(updated) });
  assert.equal(isStaleApplication(a('applied', 13 * DAY), NOW), false);
  assert.equal(isStaleApplication(a('applied', 14 * DAY), NOW), true);
  assert.equal(isStaleApplication(a('interview', 40 * DAY, 40 * DAY), NOW), false);
  assert.equal(isStaleApplication(a('applied', null, 20 * DAY), NOW), true);
  assert.equal(isStaleApplication(a('applied', null, 2 * DAY), NOW), false);
  assert.equal(isStaleApplication({ application_status: 'applied' }, NOW), false);
});
