// T28: דף משרה אחד מכל מסך. המצב "איזו משרה פתוחה" נשמר ב-hash (#/job/<id>), כך שיש קישור ישיר,
// וכפתור back של הדפדפן (או מחוות חזרה בטלפון) סוגר את הדף וחוזר למסך שממנו הגיעו.
// מורץ מ-pytest: tests/test_dashboard_job_page.py (node --test).
import { test } from 'node:test';
import assert from 'node:assert/strict';

import { createJobRouter, findJob, jobContext, jobHash, parseJobHash } from '../../dashboard/src/utils/jobRoute.js';

// window מזויף: location + history עם מחסנית, כמו בדפדפן (back מחזיר את ה-hash הקודם)
const fakeWindow = (hash = '') => {
  const entries = [{ state: null, hash }];
  let i = 0;
  const location = { pathname: '/', search: '', hash };
  const setUrl = (url) => { const h = url.indexOf('#'); location.hash = h >= 0 ? url.slice(h) : ''; };
  const history = {
    get state() { return entries[i].state; },
    get length() { return entries.length; },
    pushState(state, _t, url) { setUrl(url); entries.splice(i + 1); entries.push({ state, hash: location.hash }); i += 1; },
    replaceState(state, _t, url) { setUrl(url); entries[i] = { state, hash: location.hash }; },
    back() { if (i > 0) { i -= 1; location.hash = entries[i].hash; } },
  };
  return { location, history, entries: () => entries.length };
};

test('parseJobHash: only #/job/<number>', () => {
  assert.equal(parseJobHash('#/job/42'), 42);
  assert.equal(parseJobHash('#/job/42/'), 42);
  assert.equal(parseJobHash(''), null);
  assert.equal(parseJobHash('#main'), null);
  assert.equal(parseJobHash('#/job/abc'), null);
  assert.equal(parseJobHash(undefined), null);
  assert.equal(jobHash(7), '#/job/7');
});

test('opening a job from a screen pushes one history entry; back closes it', () => {
  const win = fakeWindow();
  const r = createJobRouter(win);
  r.open(5);
  assert.equal(r.current(), 5);
  assert.equal(win.location.hash, '#/job/5');
  assert.equal(win.entries(), 2);
  r.close();
  assert.equal(r.current(), null);
  assert.equal(win.location.hash, '');
});

test('switching to another job while one is open replaces (back still returns to the screen)', () => {
  const win = fakeWindow();
  const r = createJobRouter(win);
  r.open(5);
  r.open(6);
  r.open(7);
  assert.equal(win.entries(), 2);
  assert.equal(r.current(), 7);
  win.history.back();
  assert.equal(r.current(), null);
});

test('closing a deep link (no entry of ours) does not leave the app', () => {
  const win = fakeWindow('#/job/9');
  const r = createJobRouter(win);
  assert.equal(r.current(), 9);
  r.close();
  assert.equal(r.current(), null);
  assert.equal(win.entries(), 1);
  assert.equal(win.location.hash, '');
});

test('closing when nothing is open does nothing', () => {
  const win = fakeWindow('');
  const r = createJobRouter(win);
  r.close();
  assert.equal(win.entries(), 1);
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
