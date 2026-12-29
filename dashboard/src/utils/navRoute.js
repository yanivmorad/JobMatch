// ניווט כמו באפליקציה (T30), בלי ספריית router. המסך והמשרה הפתוחה נשמרים ב-hash ובהיסטוריה של הדפדפן,
// כך שכפתור / מחוות "חזור" בטלפון (history.back) עובדים כמו באפליקציה מותקנת.
//
// המחסנית תמיד קצרה, מעל הבית (depth 0):
//   בית (0) -> מסך (1) -> משרה (2), או בית (0) -> משרה (1), או בית (0) -> מסך (1) -> מסך משנה (2)
// - מהבית למסך: push. ממסך למסך: replace (אין שרשרת מסכים בהיסטוריה). לבית מהניווט: back אל הבית.
// - פתיחת משרה: push. ממשרה למשרה ("הבאה" אחרי "הגשתי"): replace. סגירה ("חזרה" / X): back.
// - קישור ישיר / רענון בלי מחסנית שלנו: הבית מתחת, והיעד מעליו - back מוביל לבית ולא יוצא.
// לוגיקה טהורה (navPlan / startupPlan) + router על window. נבדק ב-tests/js/nav_route.test.mjs.

import { jobHash, parseJobHash } from './jobRoute.js';

export const HOME = 'dashboard';

// ה-id של המסכים (constants/navigation.js) -> hash. הבית בלי hash.
export const TAB_HASH = {
  dashboard: '',
  active: '#/review',
  picks: '#/picks',
  applied: '#/applications',
  add: '#/intake',
  history: '#/archive',
  profile: '#/profile',
};

// מסכי משנה (T62): נפתחים מעל מסך, בלי לשונית משלהם. "חזור" מהם מוביל למסך
const SUB_HASH = { picks_settings: '#/picks/settings' };
const SUB_PARENT = { picks_settings: 'picks' };
export const rootTab = (tab) => SUB_PARENT[tab] ?? tab;

const HASH_OF = { ...TAB_HASH, ...SUB_HASH };
const HASH_TAB = Object.fromEntries(Object.entries(HASH_OF).map(([tab, hash]) => [hash, tab]));

// { tab, jobId } או null ל-hash שאינו מסך (למשל #main של קישור הדילוג). במשרה tab לא ידוע מה-hash.
export const parseRoute = (hash) => {
  const h = !hash || hash === '#' || hash === '#/' ? '' : hash.replace(/\/$/, '');
  if (h in HASH_TAB) return { tab: HASH_TAB[h], jobId: null };
  const jobId = parseJobHash(hash);
  return jobId === null ? null : { tab: null, jobId };
};

export const routeHash = ({ tab, jobId }) => (jobId !== null && jobId !== undefined ? jobHash(jobId) : HASH_OF[tab] ?? '');

const homeEntry = () => ({ depth: 0, tab: HOME, jobId: null });
const entry = (depth, tab, jobId = null) => ({ depth, tab, jobId });

// מה לעשות בהיסטוריה. cur = הרשומה הנוכחית { depth, tab, jobId } (tab = המסך שמתחת למשרה).
// action: { type: 'tab', tab } | { type: 'sub', tab } | { type: 'open', jobId } | { type: 'close' }
// מחזיר { back: n, next: { mode: 'push'|'replace', entry } | null, result }: קודם back צעדים, ואז next.
export const navPlan = (cur, action) => {
  const none = { back: 0, next: null, result: cur };
  if (action.type === 'open') {
    if (cur.jobId === action.jobId) return none;
    if (cur.jobId !== null) {
      const e = entry(cur.depth, cur.tab, action.jobId);
      return { back: 0, next: { mode: 'replace', entry: e }, result: e };
    }
    const e = entry(cur.depth + 1, cur.tab, action.jobId);
    return { back: 0, next: { mode: 'push', entry: e }, result: e };
  }

  if (action.type === 'sub') {
    // רק מהמסך שלו. מכל מקום אחר מגיעים קודם למסך
    if (cur.jobId !== null || cur.tab !== rootTab(action.tab)) return cur.tab === action.tab ? none : navPlan(cur, { type: 'tab', tab: rootTab(action.tab) });
    const e = entry(cur.depth + 1, action.tab);
    return { back: 0, next: { mode: 'push', entry: e }, result: e };
  }

  if (action.type === 'close') {
    if (cur.jobId === null) {
      const parent = rootTab(cur.tab);
      if (parent === cur.tab) return none;
      const e = entry(Math.max(1, cur.depth - 1), parent);
      return cur.depth > 1 ? { back: 1, next: null, result: e } : { back: 0, next: { mode: 'replace', entry: e }, result: e };
    }
    const result = cur.depth > 1 ? entry(cur.depth - 1, cur.tab) : homeEntry();
    if (cur.depth > 0) return { back: 1, next: null, result };
    // משרה בלי רשומה מתחתיה (לא אמור לקרות אחרי startupPlan): מחליפים בבית
    return { back: 0, next: { mode: 'replace', entry: homeEntry() }, result: homeEntry() };
  }

  // מעבר מסך מהניווט
  const { tab } = action;
  if (tab === HOME) {
    if (cur.depth === 0) return cur.jobId === null ? none : { back: 0, next: { mode: 'replace', entry: homeEntry() }, result: homeEntry() };
    return { back: cur.depth, next: null, result: homeEntry() };
  }
  const target = entry(1, tab);
  if (cur.depth === 0) return { back: 0, next: { mode: 'push', entry: target }, result: target };
  // משרה מעל מסך (פאנל "לבדיקה" בדסקטופ) או מסך משנה: חוזרים לרמת המסך, ושם מחליפים אם צריך
  if (cur.depth > 1) {
    const under = entry(1, rootTab(cur.tab));
    return { back: cur.depth - 1, next: under.tab === tab ? null : { mode: 'replace', entry: target }, result: target };
  }
  if (cur.jobId === null && cur.tab === tab) return none;
  return { back: 0, next: { mode: 'replace', entry: target }, result: target };
};

const isOurs = (state) => Boolean(state && state.jm === 1 && Number.isInteger(state.depth));

const sameRoute = (state, route) => route && (route.jobId !== null ? state.jobId === route.jobId : state.jobId === null && state.tab === route.tab);

const toEntry = (state) => entry(state.depth, state.tab, state.jobId ?? null);

// בטעינה: רשימת פעולות על ההיסטוריה. רענון (הרשומה כבר שלנו ותואמת ל-hash) - כלום.
// בית - רשומה אחת. כל יעד אחר - הבית מתחת ואז היעד, כדי ש-back יוביל לבית ולא יחוץ לאפליקציה.
export const startupPlan = (hash, state) => {
  const route = parseRoute(hash);
  if (isOurs(state) && sameRoute(state, route)) return [];
  if (!route || (route.jobId === null && route.tab === HOME)) return [{ mode: 'replace', entry: homeEntry() }];
  const below = rootTab(route.tab);
  const path = route.jobId !== null ? [entry(1, HOME, route.jobId)]
    : below === route.tab ? [entry(1, route.tab)] : [entry(1, below), entry(2, route.tab)];
  return [{ mode: 'replace', entry: homeEntry() }, ...path.map((e) => ({ mode: 'push', entry: e }))];
};

// win = window (או מזויף בבדיקה). כל פעולה מחזירה את הרשומה שאליה מגיעים. כשצריך back, ההמשך (next)
// מחכה ל-popstate (onPop), כי history.go אסינכרוני בדפדפן.
export const createNavRouter = (win) => {
  const base = () => `${win.location.pathname}${win.location.search}`;
  let last = homeEntry();
  let pending = null;

  const write = ({ mode, entry: e }) => {
    const url = `${base()}${routeHash(e)}`;
    const state = { jm: 1, ...e };
    if (mode === 'push') win.history.pushState(state, '', url);
    else win.history.replaceState(state, '', url);
    last = e;
  };

  // הרשומה הנוכחית לפי ההיסטוריה. hash שאינו מסך (#main) - נשארים במה שהיה.
  const read = () => {
    const state = win.history.state;
    const route = parseRoute(win.location.hash);
    if (!route) return last;
    if (isOurs(state) && sameRoute(state, route)) return toEntry(state);
    // רשומה שלא אנחנו כתבנו (hash שהוקלד ידנית): מסמנים אותה, משרה נפתחת מעל המסך הנוכחי
    const e = route.jobId !== null
      ? entry(last.jobId !== null ? last.depth : last.depth + 1, last.tab, route.jobId)
      : route.tab === HOME ? homeEntry() : entry(1, route.tab);
    write({ mode: 'replace', entry: e });
    return e;
  };

  const run = (plan) => {
    if (plan.back > 0) {
      pending = plan.next;
      win.history.go(-plan.back);
    } else if (plan.next) {
      write(plan.next);
    }
    return plan.result;
  };

  return {
    init() {
      const ops = startupPlan(win.location.hash, win.history.state);
      ops.forEach(write);
      last = read();
      return last;
    },
    onPop() {
      if (pending) {
        const next = pending;
        pending = null;
        write(next);
        return last;
      }
      last = read();
      return last;
    },
    current: () => last,
    navigate: (tab) => run(navPlan(last, { type: 'tab', tab })),
    openSub: (tab) => run(navPlan(last, { type: 'sub', tab })),
    open: (jobId) => run(navPlan(last, { type: 'open', jobId })),
    close: () => run(navPlan(last, { type: 'close' })),
  };
};
