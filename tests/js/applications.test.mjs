// T59: מה היא "הגשה", איפה היא מוצגת, ומה מותר לעשות בה (dashboard/src/utils/applications.js).
// הבאג: דחייה ו"ללא מענה" עוברות לארכיון, ולכן נעלמו ממסך ההגשות; ו"סריקה מחדש" של קישור כפול מחקה הגשה.
// מורץ מ-pytest: tests/test_dashboard_applications.py (node --test).
import { test } from 'node:test';
import assert from 'node:assert/strict';

import * as app from '../../dashboard/src/utils/applications.js';

const NOW = Date.parse('2026-12-09T12:00:00Z');
const daysAgo = (d) => new Date(NOW - d * 86400000).toISOString();
const job = (extra = {}) => ({ id: 1, url: 'https://x.co/1', source_url: 'https://x.co/1', status: 'COMPLETED', is_archived: false, application_status: 'pending', applied_at: null, ...extra });

// --- מה היא הגשה ---

test('isApplication: any of the five statuses, archived or not, with or without applied_at', () => {
  for (const s of ['applied', 'phone_screen', 'interview', 'rejected', 'ghosted']) {
    assert.equal(app.isApplication(job({ application_status: s })), true, s);
    assert.equal(app.isApplication(job({ application_status: s, is_archived: true })), true, s);
  }
});

test('isApplication: applied and then marked not relevant is still an application (applied_at stays)', () => {
  assert.equal(app.isApplication(job({ application_status: 'not_relevant', applied_at: daysAgo(4), is_archived: true })), true);
  assert.equal(app.isApplication(job({ application_status: 'not_relevant', is_archived: true })), false);
});

test('isApplication: a job that was never submitted is not an application', () => {
  assert.equal(app.isApplication(job()), false);
  assert.equal(app.isApplication(job({ application_status: null })), false);
  assert.equal(app.isApplication(null), false);
});

test('archive = archived and never submitted', () => {
  assert.equal(app.isInArchive(job({ is_archived: true, application_status: 'not_relevant' })), true);
  assert.equal(app.isInArchive(job({ is_archived: true, user_action: 'stale' })), true);
  for (const s of ['applied', 'rejected', 'ghosted']) assert.equal(app.isInArchive(job({ is_archived: true, application_status: s })), false, s);
  assert.equal(app.isInArchive(job({ is_archived: true, application_status: 'not_relevant', applied_at: daysAgo(4) })), false);
  assert.equal(app.isInArchive(job()), false);
});

test('board = open applications that were not taken off it', () => {
  assert.equal(app.isOnBoard(job({ application_status: 'interview' })), true);
  assert.equal(app.isOnBoard(job({ application_status: 'interview', is_archived: true })), false);
  assert.equal(app.isOnBoard(job({ application_status: 'rejected' })), false);
  assert.equal(app.isOffBoard(job({ application_status: 'interview', is_archived: true })), true);
  assert.equal(app.isOffBoard(job({ application_status: 'ghosted', is_archived: true })), false);
});

// --- סינון לפי תוצאה ---

const MIX = [
  job({ id: 1, application_status: 'applied', applied_at: daysAgo(3), updated_at: daysAgo(3) }),
  job({ id: 2, application_status: 'interview', applied_at: daysAgo(9), updated_at: daysAgo(1) }),
  job({ id: 3, application_status: 'rejected', applied_at: daysAgo(30), updated_at: daysAgo(0.1), is_archived: true }),
  job({ id: 4, application_status: 'rejected', applied_at: daysAgo(10), updated_at: daysAgo(5), is_archived: true }),
  job({ id: 5, application_status: 'ghosted', applied_at: daysAgo(45), updated_at: daysAgo(15), is_archived: true }),
  job({ id: 6, application_status: 'not_relevant', applied_at: daysAgo(6), updated_at: daysAgo(2), is_archived: true }),
];
const ids = (outcome) => app.sortApplications(MIX.filter((j) => app.matchesOutcome(j, outcome)), outcome).map((j) => j.id);

test('matchesOutcome: every application is in exactly one of open / rejected / ghosted / withdrawn', () => {
  for (const j of MIX) {
    assert.equal(['open', 'rejected', 'ghosted', 'withdrawn'].filter((o) => app.matchesOutcome(j, o)).length, 1, String(j.id));
    assert.equal(app.matchesOutcome(j, 'all'), true);
  }
});

test('outcome filters: closed ones by the time they closed, the full list by submission date', () => {
  assert.deepEqual(ids('all'), [1, 6, 2, 4, 3, 5]);
  assert.deepEqual(ids('open'), [1, 2]);
  assert.deepEqual(ids('in_talks'), [2]);
  assert.deepEqual(ids('rejected'), [3, 4]);
  assert.deepEqual(ids('ghosted'), [5]);
  assert.deepEqual(ids('withdrawn'), [6]);
});

test('sortApplications: an application without a submission date falls back to its last update', () => {
  const out = app.sortApplications([job({ id: 1, applied_at: daysAgo(5) }), job({ id: 2, application_status: 'rejected', updated_at: daysAgo(2) }), job({ id: 3 })], 'all');
  assert.deepEqual(out.map((j) => j.id), [2, 1, 3]);
});

test('every outcome filter has a label', () => {
  for (const o of app.OUTCOMES) assert.ok(o.label, o.id);
  assert.equal(app.OUTCOMES[0].id, 'open');
});

// --- טקסט ---

test('applicationLabel: a submitted job that was marked not relevant reads "you withdrew"', () => {
  assert.equal(app.applicationLabel(job({ application_status: 'not_relevant', applied_at: daysAgo(4) })), 'ויתרת');
  assert.equal(app.applicationLabel(job({ application_status: 'not_relevant' })), 'לא רלוונטי');
  assert.equal(app.applicationLabel(job({ application_status: 'rejected' })), 'דחייה');
});

test('applicationMeta: outcome, when it happened, and when it was submitted (once)', () => {
  assert.deepEqual(app.applicationMeta(MIX[3], NOW), ['דחייה', 'לפני 5 ימים', 'הוגש 29 בנוב׳']);
  assert.deepEqual(app.applicationMeta(MIX[0], NOW), ['הוגש', 'לפני 3 ימים']);
  assert.deepEqual(app.applicationMeta(job({ application_status: 'interview', is_archived: true, applied_at: daysAgo(4), updated_at: daysAgo(1) }), NOW),
    ['ראיון', 'אתמול', 'הוגש לפני 4 ימים']);
  assert.deepEqual(app.applicationMeta(job({ application_status: 'rejected' }), NOW), ['דחייה']);
});

test('staleApplications: 14+ days without an update, only what is on the board', () => {
  const old = { application_status: 'applied', applied_at: daysAgo(20) };
  const out = app.staleApplications([job({ id: 1, ...old }), job({ id: 2, ...old, is_archived: true }), job({ id: 3, application_status: 'applied', applied_at: daysAgo(3) })], NOW);
  assert.deepEqual(out.map((j) => j.id), [1]);
});

// --- ציר הזמן של ההגשה (events מ-GET /api/jobs/{id}) ---

const ev = (from, to, source, d) => ({ from_status: from, to_status: to, score: 88, source, created_at: daysAgo(d) });

test('timelineItems: what, when and who, oldest first', () => {
  const items = app.timelineItems([ev('pending', 'applied', 'agent', 5), ev('applied', 'interview', 'user', 2), ev('interview', 'ghosted', 'auto', 1)], NOW);
  assert.deepEqual(items.map((i) => [i.label, i.when, i.who]), [
    ['הוגש', 'לפני 5 ימים', 'הסוכן'], ['ראיון', 'לפני יומיים', 'אתה'], ['ללא מענה', 'אתמול', 'אוטומטי'],
  ]);
  assert.ok(items.every((i) => !i.estimated));
});

test('timelineItems: backfill has an estimated date and no "who"', () => {
  const [item] = app.timelineItems([ev('pending', 'applied', 'backfill', 21)], NOW);
  assert.equal(item.estimated, true);
  assert.equal(item.who, null);
});

test('timelineItems: withdrawing after a submission vs. a job that was never submitted', () => {
  const labels = (events) => app.timelineItems(events, NOW).map((i) => i.label);
  assert.deepEqual(labels([ev('pending', 'applied', 'user', 5), ev('applied', 'not_relevant', 'user', 1)]), ['הוגש', 'ויתרת']);
  assert.deepEqual(labels([ev('pending', 'not_relevant', 'user', 1)]), ['לא רלוונטי']);
  assert.deepEqual(labels([ev('pending', 'applied', 'user', 5), ev('applied', 'pending', 'user', 4), ev('pending', 'not_relevant', 'user', 1)]),
    ['הוגש', 'חזרה לבדיקה', 'לא רלוונטי']);
});

test('timelineItems: no events (or an older server) -> nothing to show', () => {
  assert.deepEqual(app.timelineItems([], NOW), []);
  assert.deepEqual(app.timelineItems(undefined, NOW), []);
});

// --- "סריקה מחדש" = מחיקה והוספה: אסורה על הגשה ---

const LOADED = [
  job({ id: 10, url: 'https://x.co/10', application_status: 'rejected', is_archived: true }),
  job({ id: 11, url: 'https://x.co/11' }),
  job({ id: 12, url: 'https://company.com/12', source_url: 'https://short.li/12', application_status: 'applied' }),
  job({ id: 13, url: 'https://x.co/13', application_status: 'not_relevant', applied_at: daysAgo(9), is_archived: true }),
];

test('rescanPlan: a submitted job is never deleted, whatever its stage', () => {
  assert.deepEqual(app.rescanPlan(LOADED, { id: 10, url: 'https://x.co/10' }), { kind: 'applied', job: LOADED[0] });
  assert.equal(app.rescanPlan(LOADED, { id: 13, url: 'https://x.co/13' }).kind, 'applied');
});

test('rescanPlan: found by the link when the answer has no id (409), also by the original link', () => {
  assert.equal(app.rescanPlan(LOADED, { url: 'https://x.co/10' }).job.id, 10);
  assert.equal(app.rescanPlan(LOADED, { url: 'https://short.li/12' }).kind, 'applied');
});

test('rescanPlan: the delete is by link, so another submitted row with the same link also blocks it', () => {
  const dup = job({ id: 14, url: 'https://short.li/12', status: 'DUPLICATE' });
  const plan = app.rescanPlan([...LOADED, dup], { id: 14, url: 'https://short.li/12' });
  assert.equal(plan.kind, 'applied');
  assert.equal(plan.job.id, 12);
});

test('rescanPlan: a job that was not submitted can be rescanned', () => {
  assert.deepEqual(app.rescanPlan(LOADED, { id: 11, url: 'https://x.co/11' }), { kind: 'rescan', job: LOADED[1] });
});

test('rescanPlan: a job that is not in the loaded list needs an explicit confirmation', () => {
  assert.deepEqual(app.rescanPlan(LOADED, { id: 99, url: 'https://x.co/99' }), { kind: 'unknown', job: null });
  assert.equal(app.rescanPlan([], { url: 'https://x.co/10' }).kind, 'unknown');
});

test('outcomeCounts: the exclusive groups add up to "all", also with an open application that left the board', () => {
  const jobs = [
    job({ application_status: 'applied' }), job({ application_status: 'applied' }), job({ application_status: 'interview' }),
    job({ application_status: 'applied', is_archived: true }), // הורדה מהלוח: עדיין פתוחה
    job({ application_status: 'rejected', is_archived: true }), job({ application_status: 'ghosted', is_archived: true }),
    job({ application_status: 'not_relevant', is_archived: true, applied_at: '2026-12-01T10:00:00Z' }),
  ];
  const c = app.outcomeCounts(jobs);
  assert.deepEqual(c, { open: 4, all: 7, in_talks: 1, rejected: 1, ghosted: 1, withdrawn: 1 });
  assert.equal(c.open + c.rejected + c.ghosted + c.withdrawn, c.all);
});
