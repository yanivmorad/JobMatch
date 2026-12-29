// T30: ניווט כמו באפליקציה. מחסנית חזרה בשתי רמות מעל הבית: בית -> מסך -> משרה.
// מהבית למסך = push, ממסך למסך = replace, פתיחת משרה = push, משרה למשרה = replace.
// back מדף משרה -> המסך שממנו נפתחה, עוד back -> הבית, עוד back -> יציאה (ברירת המחדל של המערכת).
// מורץ מ-pytest: tests/test_dashboard_navigation.py (node --test).
import { test } from 'node:test';
import assert from 'node:assert/strict';

import { HOME, createNavRouter, navPlan, parseRoute, rootTab, routeHash, startupPlan } from '../../dashboard/src/utils/navRoute.js';

// window מזויף: location + history עם מחסנית, כמו בדפדפן. go/back מפעילים popstate (כאן סינכרוני).
// הרשומה הראשונה מייצגת את מה שהיה לפני האפליקציה (outside), כדי לראות אם back יוצא.
const fakeWindow = (hash = '', state = null) => {
  const entries = [{ state: null, hash: 'OUTSIDE' }, { state, hash }];
  let i = 1;
  const location = { pathname: '/', search: '', hash };
  const listeners = [];
  const setUrl = (url) => { const h = url.indexOf('#'); location.hash = h >= 0 ? url.slice(h) : ''; };
  const history = {
    get state() { return entries[i].state; },
    get length() { return entries.length; },
    pushState(st, _t, url) { setUrl(url); entries.splice(i + 1); entries.push({ state: st, hash: location.hash }); i += 1; },
    replaceState(st, _t, url) { setUrl(url); entries[i] = { state: st, hash: location.hash }; },
    go(n) {
      const j = i + n;
      if (j < 0 || j >= entries.length || n === 0) return;
      i = j;
      location.hash = entries[i].hash;
      listeners.forEach((fn) => fn());
    },
    back() { this.go(-1); },
  };
  return {
    location,
    history,
    onPop: (fn) => listeners.push(fn),
    left: () => entries[i].hash === 'OUTSIDE',
    // כמה רשומות של האפליקציה יש עד המיקום הנוכחי (כולל)
    depth: () => i,
  };
};

// router + חיבור popstate, כמו ה-hook
const setup = (hash = '', state = null) => {
  const win = fakeWindow(hash, state);
  const r = createNavRouter(win);
  let route = r.init();
  win.onPop(() => { route = r.onPop(); });
  return {
    win,
    r,
    route: () => route,
    tab: (t) => { route = r.navigate(t); },
    open: (id) => { route = r.open(id); },
    close: () => { route = r.close(); },
    sub: (t) => { route = r.openSub(t); },
    back: () => win.history.back(),
  };
};

test('parseRoute / routeHash: every screen has its own hash, home has none', () => {
  assert.deepEqual(parseRoute(''), { tab: HOME, jobId: null });
  assert.deepEqual(parseRoute('#/'), { tab: HOME, jobId: null });
  assert.deepEqual(parseRoute('#/archive'), { tab: 'history', jobId: null });
  assert.deepEqual(parseRoute('#/review'), { tab: 'active', jobId: null });
  assert.deepEqual(parseRoute('#/intake'), { tab: 'add', jobId: null });
  assert.deepEqual(parseRoute('#/applications'), { tab: 'applied', jobId: null });
  assert.deepEqual(parseRoute('#/profile'), { tab: 'profile', jobId: null });
  assert.deepEqual(parseRoute('#/job/42'), { tab: null, jobId: 42 });
  assert.equal(parseRoute('#main'), null); // קישור הדילוג לתוכן: לא מסך
  assert.equal(routeHash({ tab: HOME, jobId: null }), '');
  assert.equal(routeHash({ tab: 'history', jobId: null }), '#/archive');
  assert.equal(routeHash({ tab: 'history', jobId: 7 }), '#/job/7');
});

test('navPlan: home -> screen pushes, screen -> screen replaces', () => {
  const home = { depth: 0, tab: HOME, jobId: null };
  const p1 = navPlan(home, { type: 'tab', tab: 'history' });
  assert.equal(p1.back, 0);
  assert.equal(p1.next.mode, 'push');
  assert.deepEqual(p1.next.entry, { depth: 1, tab: 'history', jobId: null });
  const p2 = navPlan(p1.next.entry, { type: 'tab', tab: 'add' });
  assert.equal(p2.next.mode, 'replace');
  assert.equal(p2.next.entry.depth, 1);
  // חזרה לבית מהניווט = back, לא push
  const p3 = navPlan(p2.next.entry, { type: 'tab', tab: HOME });
  assert.equal(p3.back, 1);
  assert.equal(p3.next, null);
});

test('navPlan: open job pushes, job -> job replaces, close goes back', () => {
  const screen = { depth: 1, tab: 'history', jobId: null };
  const o = navPlan(screen, { type: 'open', jobId: 5 });
  assert.equal(o.next.mode, 'push');
  assert.deepEqual(o.next.entry, { depth: 2, tab: 'history', jobId: 5 });
  const o2 = navPlan(o.next.entry, { type: 'open', jobId: 6 });
  assert.equal(o2.next.mode, 'replace');
  assert.deepEqual(o2.next.entry, { depth: 2, tab: 'history', jobId: 6 });
  const c = navPlan(o2.next.entry, { type: 'close' });
  assert.equal(c.back, 1);
  assert.deepEqual(c.result, screen);
});

test('home -> archive -> job -> back -> back -> back leaves the app', () => {
  const s = setup();
  s.tab('history');
  assert.equal(s.win.location.hash, '#/archive');
  s.open(5);
  assert.equal(s.win.location.hash, '#/job/5');
  assert.equal(s.win.depth(), 3);
  s.back();
  assert.deepEqual(s.route(), { depth: 1, tab: 'history', jobId: null });
  assert.equal(s.win.location.hash, '#/archive');
  s.back();
  assert.deepEqual(s.route(), { depth: 0, tab: HOME, jobId: null });
  assert.equal(s.win.location.hash, '');
  s.back();
  assert.ok(s.win.left());
});

test('screen -> screen -> screen keeps one entry above home', () => {
  const s = setup();
  s.tab('history');
  s.tab('add');
  s.tab('applied');
  s.tab('profile');
  assert.equal(s.win.depth(), 2);
  assert.equal(s.win.location.hash, '#/profile');
  s.back();
  assert.equal(s.route().tab, HOME);
});

test('home -> intake -> job from a run row -> next job (replace) -> back -> back', () => {
  const s = setup();
  s.tab('add');
  s.open(3);
  s.open(4); // "הבאה" אחרי "הגשתי"
  s.open(8);
  assert.equal(s.win.depth(), 3);
  s.back();
  assert.deepEqual(s.route(), { depth: 1, tab: 'add', jobId: null });
  s.back();
  assert.equal(s.route().tab, HOME);
});

test('job opened from home: back -> home', () => {
  const s = setup();
  s.open(9);
  assert.equal(s.win.depth(), 2);
  s.back();
  assert.deepEqual(s.route(), { depth: 0, tab: HOME, jobId: null });
});

test('the in-page back / X does exactly what back does (no duplicate entries)', () => {
  const s = setup();
  s.tab('applied');
  s.open(2);
  s.close();
  assert.deepEqual(s.route(), { depth: 1, tab: 'applied', jobId: null });
  assert.equal(s.win.depth(), 2);
  s.close(); // אין משרה פתוחה: לא קורה כלום
  assert.equal(s.win.depth(), 2);
  s.back();
  assert.equal(s.route().tab, HOME);
});

test('nav while a job is open over a screen (desktop review pane): back to the screen level, then replace', () => {
  const s = setup();
  s.tab('active');
  s.open(1);
  s.tab('history');
  assert.deepEqual(s.route(), { depth: 1, tab: 'history', jobId: null });
  assert.equal(s.win.location.hash, '#/archive');
  assert.equal(s.win.depth(), 2);
  s.back();
  assert.equal(s.route().tab, HOME);
});

test('nav home while a job is open over a screen: back to home, no new entry', () => {
  const s = setup();
  s.tab('active');
  s.open(1);
  s.tab(HOME);
  assert.deepEqual(s.route(), { depth: 0, tab: HOME, jobId: null });
  assert.equal(s.win.depth(), 1);
});

test('nav to the same screen does nothing', () => {
  const s = setup();
  s.tab('history');
  s.tab('history');
  assert.equal(s.win.depth(), 2);
  s.tab(HOME);
  s.tab(HOME);
  assert.equal(s.win.depth(), 1);
  assert.ok(!s.win.left());
});

test('deep link to a job: back -> home, not out of the app', () => {
  const s = setup('#/job/9');
  assert.deepEqual(s.route(), { depth: 1, tab: HOME, jobId: 9 });
  assert.equal(s.win.location.hash, '#/job/9');
  s.back();
  assert.deepEqual(s.route(), { depth: 0, tab: HOME, jobId: null });
  assert.ok(!s.win.left());
  s.back();
  assert.ok(s.win.left());
});

test('deep link to the archive: back -> home', () => {
  const s = setup('#/archive');
  assert.deepEqual(s.route(), { depth: 1, tab: 'history', jobId: null });
  s.back();
  assert.equal(s.route().tab, HOME);
  assert.ok(!s.win.left());
});

test('deep link to a job, then the in-page back: home', () => {
  const s = setup('#/job/9');
  s.close();
  assert.deepEqual(s.route(), { depth: 0, tab: HOME, jobId: null });
  assert.ok(!s.win.left());
});

test('reload keeps the stack (history.state survives a reload)', () => {
  const s = setup();
  s.tab('history');
  s.open(5);
  // רענון: אותו window, אותה מחסנית, router חדש
  const r2 = createNavRouter(s.win);
  assert.deepEqual(r2.init(), { depth: 2, tab: 'history', jobId: 5 });
  assert.equal(s.win.depth(), 3);
});

test('startupPlan: home stays one entry; any other route gets home underneath', () => {
  assert.equal(startupPlan('', null).length, 1);
  assert.equal(startupPlan('#main', null).length, 1);
  const p = startupPlan('#/job/4', null);
  assert.deepEqual(p.map((op) => op.mode), ['replace', 'push']);
  assert.deepEqual(p[0].entry, { depth: 0, tab: HOME, jobId: null });
  assert.deepEqual(p[1].entry, { depth: 1, tab: HOME, jobId: 4 });
  // רענון: הרשומה כבר שלנו - בלי שינוי
  assert.equal(startupPlan('#/archive', { jm: 1, depth: 1, tab: 'history', jobId: null }).length, 0);
});

test('an unknown hash (skip link #main) does not change the screen', () => {
  const s = setup();
  s.tab('history');
  s.win.history.pushState(null, '', '/#main');
  s.r.onPop();
  assert.equal(s.r.onPop().tab, 'history');
});

// T59: הגשה שנסגרה נפתחת ממסך ההגשות (לא מהארכיון), וחזרה מובילה לשם ואז לבית
test('home -> applications -> a closed application -> back -> applications -> back -> home', () => {
  const s = setup();
  s.tab('applied');
  s.open(12);
  assert.equal(s.win.location.hash, '#/job/12');
  s.back();
  assert.deepEqual(s.route(), { depth: 1, tab: 'applied', jobId: null });
  assert.equal(s.win.location.hash, '#/applications');
  s.back();
  assert.equal(s.route().tab, HOME);
});

// --- מסך משנה (T62): הגדרות של "נבחרות" ---

test('sub screen: opens above its screen, and back / close return to it', () => {
  const app = setup();
  app.tab('picks');
  assert.equal(app.win.location.hash, '#/picks');
  app.sub('picks_settings');
  assert.equal(app.win.location.hash, '#/picks/settings');
  assert.deepEqual(app.route(), { depth: 2, tab: 'picks_settings', jobId: null });
  app.back();
  assert.deepEqual(app.route(), { depth: 1, tab: 'picks', jobId: null });
  app.sub('picks_settings');
  app.close();
  assert.equal(app.win.location.hash, '#/picks');
  app.back();
  assert.equal(app.route().tab, HOME);
});

test('sub screen: the navigation bar replaces it, also with its own tab', () => {
  const app = setup();
  app.tab('picks');
  app.sub('picks_settings');
  app.tab('picks');
  assert.deepEqual([app.win.location.hash, app.win.depth()], ['#/picks', 2]);
  app.sub('picks_settings');
  app.tab('applied');
  assert.equal(app.win.location.hash, '#/applications');
  app.back();
  assert.equal(app.route().tab, HOME); // בלי שרשרת מסכים מאחור
});

test('sub screen: a direct link has its screen and the home below it', () => {
  const app = setup('#/picks/settings');
  assert.deepEqual(app.route(), { depth: 2, tab: 'picks_settings', jobId: null });
  app.back();
  assert.equal(app.win.location.hash, '#/picks');
  app.back();
  assert.equal(app.route().tab, HOME);
  assert.equal(app.win.left(), false);
});

test('rootTab: the sub screen belongs to its screen in the navigation bar', () => {
  assert.equal(rootTab('picks_settings'), 'picks');
  assert.equal(rootTab('applied'), 'applied');
});
