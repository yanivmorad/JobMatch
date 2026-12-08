// T28: דף משרה אחד מכל מסך. המצב "איזו משרה פתוחה" נשמר ב-hash (#/job/<id>), כך שיש קישור ישיר.
// ההיסטוריה (פתיחה, סגירה, קישור ישיר, back) נבדקת ב-nav_route.test.mjs (T30).
// מורץ מ-pytest: tests/test_dashboard_job_page.py (node --test).
import { test } from 'node:test';
import assert from 'node:assert/strict';

import { findJob, jobContext, jobHash, parseJobHash } from '../../dashboard/src/utils/jobRoute.js';

test('parseJobHash: only #/job/<number>', () => {
  assert.equal(parseJobHash('#/job/42'), 42);
  assert.equal(parseJobHash('#/job/42/'), 42);
  assert.equal(parseJobHash(''), null);
  assert.equal(parseJobHash('#main'), null);
  assert.equal(parseJobHash('#/job/abc'), null);
  assert.equal(parseJobHash(undefined), null);
  assert.equal(jobHash(7), '#/job/7');
});

test('findJob by numeric id from the hash', () => {
  const jobs = [{ id: 1 }, { id: 2 }];
  assert.equal(findJob(jobs, 2), jobs[1]);
  assert.equal(findJob(jobs, 3), null);
  assert.equal(findJob(jobs, null), null);
});

test('jobContext: one page, the right actions for every job', () => {
  assert.equal(jobContext({ is_archived: false, application_status: 'pending' }), 'review');
  assert.equal(jobContext({ is_archived: false, application_status: null }), 'review');
  assert.equal(jobContext({ is_archived: false, application_status: 'interview' }), 'applied');
  assert.equal(jobContext({ is_archived: true, application_status: 'not_relevant' }), 'archive');
  assert.equal(jobContext({ is_archived: true, user_action: 'stale', application_status: 'pending' }), 'archive');
});
