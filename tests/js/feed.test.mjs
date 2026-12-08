// T27 (צד הדשבורד): "הפיד" = משרות חדשות שמחכות להחלטה. משרה שסומנה "הגשתי" / "לא רלוונטי",
// או שירדה מהפיד אחרי 7 ימים בלי סימון (user_action='stale'), לא מופיעה באף רשימה של משרות חדשות.
// מורץ מ-pytest: tests/test_dashboard_job_page.py (node --test).
import { test } from 'node:test';
import assert from 'node:assert/strict';

import { feedExclusion, feedRunCounts, isInFeed, STALE_REASON } from '../../dashboard/src/utils/feed.js';

const fresh = (extra = {}) => ({
  id: 1, url: 'https://x.co/1', status: 'COMPLETED', is_archived: false, application_status: 'pending', user_action: 'none', ...extra,
});

test('new analyzed job is in the feed', () => {
  assert.equal(isInFeed(fresh()), true);
  assert.equal(isInFeed(fresh({ application_status: null, user_action: null })), true);
});

test('job still in the pipeline or failed is not in the feed', () => {
  assert.equal(isInFeed(fresh({ status: 'WAITING_FOR_AI' })), false);
  assert.equal(isInFeed(fresh({ status: 'FAILED_SCRAPE' })), false);
});

test('applied job is not in the feed, even if application_status was not updated yet', () => {
  assert.equal(isInFeed(fresh({ user_action: 'applied' })), false);
  assert.equal(isInFeed(fresh({ application_status: 'applied' })), false);
  assert.equal(isInFeed(fresh({ application_status: 'interview' })), false);
});

test('ignored / not relevant job is not in the feed, even if it left the archive (retry)', () => {
  assert.equal(isInFeed(fresh({ user_action: 'ignored' })), false);
  assert.equal(isInFeed(fresh({ application_status: 'not_relevant' })), false);
  assert.equal(isInFeed(fresh({ application_status: 'rejected', user_action: 'ignored' })), false);
});

test('stale job (7 days without a decision) is not in the feed, archived or not', () => {
  assert.equal(isInFeed(fresh({ user_action: 'stale', is_archived: true })), false);
  assert.equal(isInFeed(fresh({ user_action: 'stale' })), false);
});

test('archived job is not in the feed', () => {
  assert.equal(isInFeed(fresh({ is_archived: true, user_action: 'archive' })), false);
});

test('feedExclusion: label for every reason', () => {
  assert.equal(feedExclusion(fresh()), null);
  assert.equal(feedExclusion(fresh({ user_action: 'applied', application_status: 'applied' })).label, 'כבר הגשת');
  assert.equal(feedExclusion(fresh({ application_status: 'phone_screen' })).kind, 'applied');
  assert.equal(feedExclusion(fresh({ user_action: 'ignored', application_status: 'not_relevant' })).label, 'סומנה לא רלוונטית');
  assert.equal(feedExclusion(fresh({ user_action: 'stale', is_archived: true })).kind, 'stale');
  assert.equal(feedExclusion(fresh({ application_status: 'rejected', user_action: 'ignored', is_archived: true })).kind, 'closed');
  assert.equal(feedExclusion(fresh({ is_archived: true, user_action: 'archive' })).kind, 'archived');
});

test('feedExclusion is null for jobs that are not completed (they are not "new" yet)', () => {
  assert.equal(feedExclusion(fresh({ status: 'WAITING_FOR_SCRAPE' })), null);
});

test('stale reason text for the archive', () => {
  assert.equal(STALE_REASON, 'ירדה מהפיד – 7 ימים בלי סימון');
});

test('feedRunCounts: completed jobs in the run split to new vs already handled', () => {
  const run = [
    fresh({ id: 1 }),
    fresh({ id: 2, user_action: 'applied', application_status: 'applied' }),
    fresh({ id: 3, user_action: 'ignored', application_status: 'not_relevant', is_archived: true }),
    fresh({ id: 4, status: 'SCRAPING' }),
  ];
  assert.deepEqual(feedRunCounts(run), { fresh: 1, handled: 2 });
});
