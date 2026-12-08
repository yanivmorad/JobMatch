// T29: טקסט ארוך במסך הקליטה (dashboard/src/utils/intakeText.js).
// ספירה חיה של תווים וקישורים, מגבלת השרת (200,000 תווים) לפני השליחה, ו-debounce לתצוגה המקדימה
// שגדל עם אורך הטקסט, כדי שהדבקה של עשרות הודעות לא תשלח בקשה כבדה על כל עצירה קצרה.
import { test } from 'node:test';
import assert from 'node:assert/strict';

import * as t from '../../dashboard/src/utils/intakeText.js';

const message = (i) => `משרת פיתוח ${i} בחברה גדולה, היברידי. פרטים: https://jobs.example.com/view/${i}?utm_source=wa\n`;

test('the server limit is 200,000 characters', () => {
  assert.equal(t.MAX_RAW_TEXT_CHARS, 200_000);
});

test('countLinks counts distinct http(s) and www links', () => {
  assert.equal(t.countLinks(''), 0);
  assert.equal(t.countLinks('אין כאן קישורים'), 0);
  assert.equal(t.countLinks('a https://a.com/1 b http://b.co.il/x c www.c.com/j'), 3);
  // אותו קישור פעמיים (הודעה שהועברה פעמיים) נספר פעם אחת
  assert.equal(t.countLinks('https://a.com/1 שוב https://a.com/1'), 1);
  // סימני פיסוק בסוף הקישור לא יוצרים קישור "אחר"
  assert.equal(t.countLinks('ראו https://a.com/1. וגם (https://a.com/1)'), 1);
});

test('a paste of ~50 messages with ~80 links is counted quickly', () => {
  const text = Array.from({ length: 80 }, (_, i) => message(i)).join('').repeat(8);
  assert.ok(text.length > 30_000);
  const start = performance.now();
  assert.equal(t.countLinks(text), 80);
  assert.ok(performance.now() - start < 200);
});

test('textLimit: over the limit blocks sending, near the limit warns', () => {
  assert.equal(t.textLimit(0).over, false);
  assert.equal(t.textLimit(0).near, false);
  assert.equal(t.textLimit(1000).near, false);
  assert.equal(t.textLimit(190_000).near, true);
  assert.equal(t.textLimit(200_000).over, false);
  assert.equal(t.textLimit(200_000).near, true);
  assert.equal(t.textLimit(200_001).over, true);
  assert.equal(t.textLimit(200_001).near, false);
});

// T31a: המכסה ("/ 200,000") מוצגת רק מעל 80% ממנה. הדבקה רגילה מציגה רק "140 תווים"
test('textLimit: the max is shown only above 80% of it', () => {
  assert.equal(t.textLimit(140).showMax, false);
  assert.equal(t.textLimit(159_999).showMax, false);
  assert.equal(t.textLimit(160_001).showMax, true);
  assert.equal(t.textLimit(200_001).showMax, true);
});

test('shouldPreview: only non-empty text within the limit goes to the server', () => {
  assert.equal(t.shouldPreview(''), false);
  assert.equal(t.shouldPreview('   \n '), false);
  assert.equal(t.shouldPreview('https://a.com/1'), true);
  assert.equal(t.shouldPreview('x'.repeat(200_001)), false);
});

test('previewDelay grows with the text, so a long paste is not re-sent on every pause', () => {
  const short = t.previewDelay(200);
  const medium = t.previewDelay(10_000);
  const long = t.previewDelay(60_000);
  assert.ok(short >= 250 && short <= 400, `short=${short}`);
  assert.ok(medium > short);
  assert.ok(long > medium);
  assert.ok(long <= 1500, `long=${long}`);
});

test('formatCount uses thousands separators', () => {
  assert.equal(t.formatCount(0), '0');
  assert.equal(t.formatCount(200000), '200,000');
});
