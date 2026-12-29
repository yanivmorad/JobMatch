// T62: "נבחרות" - מה מוצג על משרה שהמערכת מצאה, מה נשלח בהגדרות, ומה אומרים כשמשהו חסר.
// מורץ מ-pytest: tests/test_dashboard_discovery.py (node --test).
import { test } from 'node:test';
import assert from 'node:assert/strict';

import * as d from '../../dashboard/src/utils/discovery.js';
import { careerFacts, careerStep } from '../../dashboard/src/utils/careerFacts.js';
import { feedExclusion, feedRunCounts, isInFeed } from '../../dashboard/src/utils/feed.js';

const NOW = new Date(2026, 11, 29, 14, 0).getTime();
const at = (h, day = 29) => new Date(2026, 11, day, h, 3).toISOString();

const job = (o = {}) => ({
  id: 24, url: 'u', status: 'COMPLETED', application_status: 'pending', is_archived: false, recommendation: 'להגיש',
  career_step: 'upgrade', career_step_reason: 'ניהול', salary_quote: '28,000-34,000 ₪', conditions: ['היברידי'], ...o,
});
const pick = (o = {}) => ({
  id: 1, company: 'א', title: 'CSM', location: 'תל אביב', url: 'https://x/1', decided_at: at(8), state: 'selected', skip_reason: null,
  chance: 72, interest: 85, career_step: 'parallel', reason: 'ניסיון', agent_apply_approved: false, job: job(), ...o,
});

test('careerStep: a tag only for a known step', () => {
  assert.deepEqual(careerStep('upgrade'), { key: 'upgrade', label: 'שדרוג' });
  assert.equal(careerStep('parallel').label, 'מקבילה');
  assert.equal(careerStep('step_down').label, 'ירידה');
  for (const none of ['unclear', null, undefined, 'other']) assert.equal(careerStep(none), null);
});

test('careerFacts: null for an old analysis, and salary is never invented', () => {
  assert.equal(careerFacts({}), null);
  assert.equal(careerFacts({ salary_quote: null, conditions: [], career_step: 'unclear', career_step_reason: 'x' }), null);
  const f = careerFacts({ career_step: 'parallel', career_step_reason: 'אותו דרג', conditions: ['רכב'] });
  assert.deepEqual(f, { step: { key: 'parallel', label: 'מקבילה' }, stepReason: 'אותו דרג', salary: null, conditions: ['רכב'] });
});

test('pickView: the full analysis decides the step, also when it says "unclear"', () => {
  assert.equal(d.pickView(pick()).step.key, 'upgrade');
  assert.equal(d.pickView(pick({ job: job({ career_step: 'unclear' }) })).step, null);
  assert.equal(d.pickView(pick({ job: job({ career_step: null }) })).step.key, 'parallel');
  assert.equal(d.pickView(pick({ job: job({ status: 'WAITING_FOR_AI', career_step: null }) })).step.key, 'parallel');
});

test('pickView: the chance is the one of the job page, once there is a full analysis', () => {
  assert.equal(d.pickView(pick()).chance, 72);
  assert.equal(d.pickView(pick(), [job({ acceptance_probability: 40 })]).chance, 40);
  assert.equal(d.pickView(pick(), [job({ acceptance_probability: 40, status: 'WAITING_FOR_AI' })]).chance, 72);
});

test('pickView: a job still in analysis shows its state, without salary', () => {
  const v = d.pickView(pick({ job: job({ status: 'WAITING_FOR_AI', salary_quote: null, conditions: [] }) }));
  assert.deepEqual(v.state, { kind: 'processing', label: 'ממתין לניתוח' });
  assert.equal(v.analyzed, false);
  assert.equal(v.salary, null);
});

test('pickView: states of removed, failed, decided and submitted jobs', () => {
  const kind = (j) => d.pickView(pick({ job: j })).state?.kind ?? null;
  assert.equal(kind(null), 'removed');
  assert.equal(kind(job()), null);
  assert.equal(kind(job({ status: 'FAILED_SCRAPE' })), 'failed');
  assert.equal(kind(job({ application_status: 'not_relevant', is_archived: true })), 'closed');
  assert.equal(kind(job({ is_archived: true })), 'closed');
  assert.deepEqual(d.pickView(pick({ job: job({ application_status: 'interview' }) })).state, { kind: 'applied', label: 'ראיון' });
});

test('pickView: the row on the screen wins over the answer of the server (optimistic update)', () => {
  const v = d.pickView(pick(), [job({ application_status: 'applied', agent_apply_approved: true })]);
  assert.equal(v.state.kind, 'applied');
  assert.equal(v.approved, false); // כבר הוגשה: לאישור אין משמעות
  assert.equal(d.pickView(pick(), [job({ agent_apply_approved: true })]).approved, true);
  assert.equal(d.pickView(pick({ agent_apply_approved: true })).approved, true);
});

test('pickViews: an open job without a pick (its company was removed) stays, without duplicates', () => {
  const lost = job({ id: 30, is_discovery: true, recommendation: 'לא להגיש', job_title: 'TAM', company: 'ב', acceptance_probability: 40 });
  const views = d.pickViews([pick()], [job({ is_discovery: true }), lost, job({ id: 31 })]);
  assert.deepEqual(views.map((v) => v.job.id), [24, 30]);
  assert.deepEqual([views[1].title, views[1].company, views[1].chance, views[1].interest ?? null], ['TAM', 'ב', 40, null]);
});

test('removed job: one line says it (no reason next to it), last in the list, and counted where it is shown', () => {
  const gone = pick({ id: 2, job: null, career_step: 'upgrade', reason: 'ניסיון מתאים' });
  const views = d.pickViews([gone, pick()], [job({ id: 30, is_discovery: true })]);
  assert.deepEqual(views.map((v) => v.state?.kind ?? null), [null, null, 'removed']);
  assert.equal(views[2].reason, null);
  assert.equal(views[0].reason, 'ניסיון');
  assert.equal(views.filter((v) => d.matchesPickFilter(v, 'upgrade')).at(-1).state.kind, 'removed');
});

test('filters: all / upgrade / parallel. "not to apply" stays for comparison', () => {
  const views = [
    d.pickView(pick()),
    d.pickView(pick({ job: job({ career_step: 'parallel', recommendation: 'לא להגיש' }) })),
    d.pickView(pick({ job: job({ career_step: 'unclear' }) })),
  ];
  const n = (f) => views.filter((v) => d.matchesPickFilter(v, f)).length;
  assert.deepEqual([n('all'), n('upgrade'), n('parallel')], [3, 1, 1]);
});

test('feed: a discovery job is in "for review" only when the recommendation is to apply', () => {
  assert.equal(isInFeed(job({ is_discovery: true })), true);
  const no = job({ is_discovery: true, recommendation: 'לא להגיש' });
  assert.equal(isInFeed(no), false);
  assert.equal(isInFeed(job({ recommendation: 'לא להגיש' })), true); // משרה שהמשתמש הוסיף: כמו קודם
  assert.deepEqual(feedExclusion(no), { kind: 'picks', label: 'בנבחרות' });
  assert.deepEqual(feedRunCounts([no, job()]), { fresh: 1, handled: 0 }); // לא "כבר טופלה"
  assert.equal(d.isOpenPick(no), true);
  assert.equal(d.isOpenPick(job({ is_discovery: true, application_status: 'applied' })), false);
  assert.equal(d.isOpenPick(job()), false);
});

test('skipView: plain Hebrew for every reason, with the detail only when it adds something', () => {
  for (const r of ['blocker', 'low_chance', 'low_interest', 'over_limit', 'unranked', 'duplicate']) {
    assert.match(d.skipView({ skip_reason: r, reason: 'x' }).why, /[א-ת]/, r);
  }
  assert.equal(d.skipView({ skip_reason: 'blocker', reason: 'נדרשות 7 שנים' }).detail, 'נדרשות 7 שנים');
  assert.equal(d.skipView({ skip_reason: 'unranked', reason: 'חסרה בתשובת המודל' }).detail, null);
});

test('addTerms: splits, trims, no duplicates, server limits', () => {
  assert.deepEqual(d.addTerms(['CSM'], ' csm , Customer  Success\n;'), ['CSM', 'Customer Success']);
  assert.equal(d.addTerms([], 'a'.repeat(80))[0].length, 60);
  assert.equal(d.addTerms(Array.from({ length: 30 }, (_, i) => `t${i}`), 'new').length, 30);
});

test('locations: whole country and regions replace each other, and the list is never empty', () => {
  assert.deepEqual(d.toggleRegion(['ישראל'], 'מרכז'), ['מרכז']);
  assert.deepEqual(d.toggleRegion(['מרכז'], 'שרון'), ['מרכז', 'שרון']);
  assert.deepEqual(d.toggleRegion(['מרכז', 'חיפה'], 'ישראל'), ['ישראל', 'חיפה']);
  assert.deepEqual(d.toggleRegion(['מרכז'], 'מרכז'), ['ישראל']); // ריק = גם חו"ל
  assert.deepEqual(d.addPlace(['ישראל'], 'חיפה'), ['חיפה']);
  assert.deepEqual(d.removePlace(['חיפה'], 'חיפה'), ['ישראל']);
  assert.deepEqual(d.customPlaces(['מרכז', 'חיפה', 'ישראל']), ['חיפה']);
});

const overview = (o = {}) => ({
  settings: { enabled: false, include: [], exclude: [], locations: ['ישראל'], allow_remote: false, daily_limit: 5, roles: [] },
  roles: [{ title: 'א', selected: false }, { title: 'ב', selected: false }],
  companies: [], last_run: null, running: false, blocked_by: 'disabled', ...o,
});

test('needsSetup: only before the first run, while something is missing', () => {
  assert.equal(d.needsSetup(overview()), true);
  assert.equal(d.needsSetup(overview({ running: true })), false);
  assert.equal(d.needsSetup(overview({ blocked_by: null })), false);
  assert.equal(d.needsSetup(overview({ last_run: { finished_at: at(8) } })), false);
  assert.equal(d.needsSetup(null), false);
});

test('withSettings / missingForRun: the choice of a role counts before the server answers', () => {
  const o = d.withSettings(overview(), { roles: ['ב'] });
  assert.deepEqual(o.roles.map((r) => r.selected), [false, true]);
  assert.equal(d.missingForRun(overview()), 'no_terms');
  assert.equal(d.missingForRun(o), 'no_companies');
  assert.equal(d.missingForRun({ ...o, companies: [{ active: false }] }), 'no_companies');
  assert.equal(d.missingForRun({ ...o, companies: [{ active: true }] }), null);
});

test('clockText / nextRunText', () => {
  assert.equal(d.clockText(at(17), NOW), 'היום ב-17:03');
  assert.equal(d.clockText(at(9, 30), NOW), 'מחר ב-09:03');
  assert.equal(d.clockText(null, NOW), null);
  assert.equal(d.nextRunText(null, NOW), null);
  assert.equal(d.nextRunText(at(9, 30), NOW), 'החיפוש הבא: מחר ב-09:03');
  assert.equal(d.nextRunText(at(8), NOW), 'החיפוש הבא יתחיל בקרוב');
});

test('lastRunView: result, note, error, and a run that was cut', () => {
  const run = { finished_at: at(8), scanned: 59, new: 6, matched: 6, selected: 2, error: null, note: null };
  assert.deepEqual(d.lastRunView(run), { text: '59 משרות נקראו, 2 נבחרו.', tone: 'info' });
  assert.match(d.lastRunView({ ...run, selected: 0, note: 'המשרות של היום כבר מוינו.' }).text, /לא נבחרה משרה חדשה\. המשרות של היום/);
  assert.deepEqual(d.lastRunView({ ...run, error: 'ה-AI לא ענה.' }), { text: 'ה-AI לא ענה.', tone: 'danger' });
  assert.equal(d.lastRunView({ ...run, finished_at: null }).tone, 'warn');
  assert.match(d.lastRunView({ ...run, finished_at: null }, true).text, /עד עכשיו/);
  assert.match(d.lastRunView(null).text, /עוד לא היה חיפוש/);
});

test('discoveryError: a clear message for 409, 422, 429, 501 and no connection', () => {
  const err = (status, detail) => ({ response: { status, data: { detail } } });
  assert.equal(d.discoveryError(err(409, 'החיפוש כבר רץ.')).message, 'החיפוש כבר רץ.');
  assert.match(d.discoveryError(err(422, [{ loc: ['body'], msg: 'too long' }])).message, /[א-ת]/);
  const late = d.discoveryError(err(429, { message: 'רץ לפני רגע.', retry_at: at(14) }));
  assert.equal(d.errorText(late, NOW), 'רץ לפני רגע. אפשר שוב היום ב-14:03.');
  assert.match(d.discoveryError(err(501, 'עוד לא מומש (T61)')).message, /עוד לא זמין/);
  assert.doesNotMatch(d.discoveryError(err(501, 'עוד לא מומש (T61)')).message, /T61/);
  assert.match(d.discoveryError({}).message, /אין חיבור/);
  assert.equal(d.discoveryError(err(500, 'Internal Server Error'), 'נכשל').message, 'נכשל');
});
