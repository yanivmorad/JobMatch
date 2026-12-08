// בדיקות ללוגיקת הארכיון/הקליטה/שגיאת החיבור (dashboard/src/utils/screenView.js). מורץ מ-pytest.
import { test } from 'node:test';
import assert from 'node:assert/strict';

import { DEV_SERVER_COMMAND, closeReason, connectionErrorHint, failedToggleLabel, sortByClosed } from '../../dashboard/src/utils/screenView.js';

const NOW = Date.parse('2026-12-09T12:00:00Z');
const daysAgo = (d) => new Date(NOW - d * 86400000).toISOString();

test('closeReason: not relevant with relative time', () => {
  assert.equal(closeReason({ application_status: 'not_relevant', user_action: 'ignored', updated_at: daysAgo(3) }, NOW).text, 'לא רלוונטי · לפני 3 ימים');
});

test('closeReason: stale feed beats the application status', () => {
  const r = closeReason({ application_status: 'pending', user_action: 'stale', updated_at: daysAgo(1) }, NOW);
  assert.equal(r.kind, 'stale');
  assert.equal(r.text, 'ירדה מהפיד · אתמול');
});

test('closeReason: closed application names the outcome', () => {
  const r = closeReason({ application_status: 'rejected', user_action: 'applied', updated_at: daysAgo(2) }, NOW);
  assert.equal(r.text, 'הגשה נסגרה (דחייה) · לפני יומיים');
  assert.ok(closeReason({ application_status: 'ghosted' }, NOW).text.startsWith('הגשה נסגרה (ללא מענה)'));
});

test('closeReason: no timestamp -> reason only, no dangling separator', () => {
  assert.equal(closeReason({ application_status: 'not_relevant' }, NOW).text, 'לא רלוונטי');
});

test('sortByClosed: latest closed first, missing dates last', () => {
  const out = sortByClosed([{ id: 1, updated_at: daysAgo(5) }, { id: 2 }, { id: 3, updated_at: daysAgo(1) }]);
  assert.deepEqual(out.map((j) => j.id), [3, 1, 2]);
});

test('failedToggleLabel: count plus show/hide', () => {
  assert.equal(failedToggleLabel(3, false), '3 נכשלו – הצג');
  assert.equal(failedToggleLabel(3, true), '3 נכשלו – הסתר');
  assert.equal(failedToggleLabel(1, false), '1 נכשלה – הצג');
});

test('connectionErrorHint: command only in dev', () => {
  assert.ok(!connectionErrorHint(false).includes('python'));
  assert.ok(!connectionErrorHint(true).includes('python'));
  assert.equal(DEV_SERVER_COMMAND, 'python src/server.py');
});
