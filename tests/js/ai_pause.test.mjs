import { test } from 'node:test';
import assert from 'node:assert/strict';
import { aiPauseText } from '../../dashboard/src/utils/aiPause.js';

const QUOTA = 'המכסה היומית של Gemini';
const BUSY = 'שירות ה-AI עמוס כרגע';

test('מכסה יומית - הנוסח הקיים', () => {
  for (const reason of ['Gemini daily quota exhausted', 'GEMINI_RPD=20 reached']) {
    const text = aiPauseText(reason, 3);
    assert.ok(text.includes(QUOTA), reason);
    assert.ok(text.includes('3 משרות ממתינות'));
  }
});

test('עומס, 429 רגעי, סיבה חסרה או לא מוכרת - נוסח ניטרלי', () => {
  for (const reason of ['gemini-x overloaded (503)', 'Gemini 429', 'משהו אחר', '', null, undefined]) {
    const text = aiPauseText(reason, 2);
    assert.ok(text.startsWith(BUSY), String(reason));
    assert.ok(!text.includes('המכסה'), String(reason));
    assert.ok(text.includes('2 משרות ממתינות'));
  }
});
