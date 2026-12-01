# פרומפט פתיחה לסשן הראשי (המתאם)

מדביקים את זה בסשן חדש של Claude Code מתיקיית השורש. `CLAUDE.md` נטען לבד; הפרומפט רק מניע את המחזור.

```
אתה המתאם של JobMatch (CLAUDE.md). טען את ה-skill orchestrate ועבוד לפיו.

1. התמצאות: git, docs/BOARD.md מ-origin/main, worktrees וענפים פתוחים, ומצב השירות ב-Render
   (אם אין .claude/deploy.local.json, תן ל-deployer למלא אותו בלי לפרוס).
2. מעבר למבנה החדש, כמשימת הגל הראשון: ב-BOARD טבלת "סשנים" הופכת ל"סוכנים" (api-dev, pipeline-dev,
   dashboard-dev, infra-dev, code-reviewer, local-verifier, deployer) עם אותה בעלות, ו-docs/sessions/S-*.md
   מסומנים כהיסטוריים. הקבצים החדשים (CLAUDE.md, .claude/agents/*, .claude/skills/orchestrate,
   docs/sessions/MAIN.md, .gitignore, השינוי ב-db-tests) עוד לא ב-commit: הם נכנסים באותו גל.
3. תוכנית לכל מה שפתוח בלוח: המשימות, הממצאים והחסמים. מה שדורש פעולה שלי ב-Render או אצל ספק
   (למשל החלפת API_TOKEN) – רק לרשום כשאלה אליי, לא לבצע.
   גלים לפי תלויות ובעלות, עד 3 סוכנים במקביל, פריסה ואימות בענן בסוף כל גל.
4. המטרה שלי לסשן הזה: <למלא, או "לסגור את הלוח">

הצג תוכנית אחת בפורמט של orchestrate, ואת השאלות שבאמת צריכות אותי.
אחרי "מאשר": רוץ עד הסוף לפי כללי האוטונומיה ב-CLAUDE.md, בלי לעצור, ותן לי דוח סיום.
```

## בפעמים הבאות
```
אתה המתאם (CLAUDE.md, skill orchestrate). התמצאות קצרה, ואז:
<מה אני רוצה: פיצ'ר / באג / "תמשיך מהלוח">
תוכנית → אני מאשר → עד הענן, דוח סיום.
```
