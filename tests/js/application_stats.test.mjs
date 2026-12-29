// T59: הסיכום בראש מסך ההגשות (dashboard/src/utils/applicationStats.js), מ-GET /api/applications/stats.
// מורץ מ-pytest: tests/test_dashboard_applications.py (node --test).
import { test } from 'node:test';
import assert from 'node:assert/strict';

import {
  MIN_SAMPLE, bandLabel, medianText, sourceLabel, statsKey, statsView,
} from '../../dashboard/src/utils/applicationStats.js';

const group = (key, value, total, positive, rejected, noResponse) => ({ [key]: value, total, responded_positive: positive, rejected, no_response: noResponse });
const STATS = {
  total: 20, open: 8, no_response: 7, rejected: 5, reached_phone_screen: 2, reached_interview: 3, last_30_days: 6, median_days_to_response: 5.0,
  by_score: [group('band', '80+', 12, 3, 2, 3), group('band', '60-79', 8, 1, 3, 4), group('band', '<60', 0, 0, 0, 0), group('band', 'unknown', 0, 0, 0, 0)],
  by_source: [group('source', 'web', 15, 3, 4, 5), group('source', 'agent', 5, 1, 1, 2)],
};
const apps = (counts) => Object.entries(counts).flatMap(([s, n]) => Array.from({ length: n }, (_, i) => ({ id: `${s}${i}`, application_status: s })));
const APPS = apps({ applied: 5, phone_screen: 1, interview: 2, rejected: 5, ghosted: 7 });

test('statsView: answered = in talks or rejected, and answered + no response + waiting = submitted', () => {
  const v = statsView(STATS, APPS);
  assert.equal(v.total, 20);
  assert.equal(v.answered, 8);
  assert.equal(v.rejected, 5);
  assert.equal(v.noResponse, 7);
  assert.equal(v.waiting, 5);
  assert.equal(v.answered + v.noResponse + v.waiting, v.total);
  assert.equal(v.answerRate, 40);
  assert.equal(v.withdrawn, 0);
});

test('statsView: withdrawn applications are listed but not in the server total, so they are counted apart', () => {
  const v = statsView(STATS, [...APPS, { id: 'w', application_status: 'not_relevant', applied_at: '2026-12-01T10:00:00Z' }]);
  assert.equal(v.withdrawn, 1);
  assert.equal(v.total, 20);
  assert.equal(v.waiting, 5);
});

test('statsView: fewer than 10 submissions -> numbers only, no percentage', () => {
  const v = statsView({ ...STATS, total: 9, no_response: 4, rejected: 2 }, apps({ applied: 2, interview: 1, rejected: 2, ghosted: 4 }));
  assert.equal(v.answered, 3);
  assert.equal(v.answerRate, null);
  assert.equal(MIN_SAMPLE, 10);
});

test('statsView: the small-sample rule applies to every group separately, empty groups are dropped', () => {
  const v = statsView(STATS, APPS);
  assert.deepEqual(v.byScore.map((g) => [g.label, g.total, g.rate]), [['80 ומעלה', 12, 25], ['60 עד 79', 8, null]]);
  assert.deepEqual(v.bySource.map((g) => [g.label, g.total, g.positive, g.rejected, g.noResponse, g.rate]),
    [['הדבקה בדשבורד', 15, 3, 4, 5, 20], ['הסוכן', 5, 1, 1, 2, null]]);
});

test('statsView: the list is ahead of the stats for a moment -> never more answers than submissions', () => {
  const v = statsView({ ...STATS, total: 10, no_response: 7, rejected: 3 }, APPS);
  assert.ok(v.answered <= 3);
  assert.ok(v.waiting >= 0);
});

test('statsView: nothing submitted, or no stats yet -> no summary', () => {
  assert.equal(statsView({ ...STATS, total: 0 }, []), null);
  assert.equal(statsView(null, APPS), null);
});

test('medianText: null has no text, and days read like a person says them', () => {
  assert.equal(medianText(null), null);
  assert.equal(medianText(undefined), null);
  assert.equal(medianText(0.3), 'פחות מיום');
  assert.equal(medianText(1.0), 'יום');
  assert.equal(medianText(2.2), 'יומיים');
  assert.equal(medianText(5.0), '5 ימים');
});

test('labels: every source the server writes is in Hebrew, an unknown one is shown as is', () => {
  for (const s of ['web', 'extension', 'manual', 'whatsapp', 'telegram', 'agent', 'unknown']) assert.match(sourceLabel(s), /[א-ת]/, s);
  assert.equal(sourceLabel('new-channel'), 'new-channel');
  assert.equal(sourceLabel(null), sourceLabel('unknown'));
  assert.equal(bandLabel('<60'), 'מתחת ל-60');
  assert.equal(bandLabel('unknown'), 'בלי ציון');
});

test('statsKey: changes only with what the server confirmed (not with an optimistic edit)', () => {
  const jobs = [{ id: 1, application_status: 'applied', updated_at: '2026-12-01T10:00:00Z' }, { id: 2, application_status: 'pending', updated_at: '2026-12-02T10:00:00Z' }];
  const key = statsKey(jobs);
  assert.equal(statsKey([{ ...jobs[0], application_status: 'rejected' }, jobs[1]]), key);
  assert.notEqual(statsKey([{ ...jobs[0], updated_at: '2026-12-03T10:00:00Z' }, jobs[1]]), key);
  assert.notEqual(statsKey([jobs[1]]), key);
  assert.equal(statsKey([]), '0:');
});
