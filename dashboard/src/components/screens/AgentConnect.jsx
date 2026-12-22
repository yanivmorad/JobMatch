import React, { useCallback, useEffect, useState } from 'react';
import { AlertCircle, Bot, Check, Copy, KeyRound, Loader2, TriangleAlert } from 'lucide-react';
import Button from '../ui/Button';
import { taskService } from '../../services/taskService';
import { useConfirm } from '../../hooks/useConfirm';
import { agentApiBase } from '../../utils/agentApi';
import { relativeTime } from '../../utils/jobView';
import { describeError } from '../../utils/errorLog';

const copyText = async (text) => {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    // הקשר לא מאובטח (http ברשת מקומית) או הרשאה חסומה: חלופה דרך textarea זמני
    try {
      const area = document.createElement('textarea');
      area.value = text;
      area.setAttribute('readonly', '');
      area.style.position = 'fixed';
      area.style.insetInlineStart = '-9999px';
      document.body.appendChild(area);
      area.select();
      const ok = document.execCommand('copy');
      area.remove();
      return ok;
    } catch {
      return false;
    }
  }
};

// שדה להעתקה. multiline: טקסט ארוך (הערה/משימה) בתיבה רב-שורתית; shown: טקסט תצוגה שונה מהערך המועתק
const CopyField = ({ label, value, shown, multiline = false }) => {
  const [state, setState] = useState('idle');
  const onCopy = async () => {
    setState((await copyText(value)) ? 'done' : 'failed');
    setTimeout(() => setState('idle'), 2500);
  };
  const fieldClass = 'flex-1 min-w-0 rounded-md border border-line-strong bg-surface px-3 font-mono text-[13px] focus:outline-2 focus:outline-accent focus:outline-offset-1';
  return (
    <div className="flex flex-col gap-1">
      <span className="text-xs font-semibold text-ink-2">{label}</span>
      <div className={`flex gap-2 ${multiline ? 'items-start' : 'items-center'}`}>
        {shown ? (
          <span className="flex-1 min-w-0 text-[13px] text-ink-2">{shown}</span>
        ) : multiline ? (
          <textarea
            readOnly
            dir="ltr"
            rows={4}
            value={value}
            aria-label={label}
            onFocus={(e) => e.target.select()}
            className={`${fieldClass} py-2 leading-relaxed resize-none`}
          />
        ) : (
          <input
            readOnly
            dir="ltr"
            value={value}
            aria-label={label}
            onFocus={(e) => e.target.select()}
            className={`${fieldClass} h-10 touch:h-11`}
          />
        )}
        <Button variant="secondary" onClick={onCopy} className="shrink-0">
          {state === 'done' ? <><Check size={15} aria-hidden />הועתק</> : <><Copy size={15} aria-hidden />העתקה</>}
        </Button>
      </div>
      {state === 'failed' && <span role="alert" className="text-xs text-danger">ההעתקה נחסמה בדפדפן. סמן את הטקסט והעתק ידנית.</span>}
    </div>
  );
};

const SAMPLE_TASK = 'Check my Gmail from the last 14 days for replies to the job applications listed in JobMatch and update their status according to the instructions. Then send me a short summary.';

// משימה לדוגמה לחיפוש יזום (T43): הקריטריונים שהמשתמש כותב בשדה נכנסים לסוף המשימה שמועתקת
const CRITERIA_PLACEHOLDER = '[Write your criteria here: role, seniority, location, keywords, what to avoid]';
const searchTask = (criteria) => [
  'Search job sites and company career pages for new jobs that clearly match my criteria below, and send them to JobMatch with found_by "agent" according to the instructions:',
  'direct links to job postings only, a short note in Hebrew on why each job matches, never send the same link twice, max 20 links per request and 50 per day.',
  'Then send me a short summary of what you sent.',
  '',
  'My criteria:',
  criteria.trim() || CRITERIA_PLACEHOLDER,
].join('\n');

const TokenRow = ({ token, now, onRevoke }) => {
  const revoked = Boolean(token.revoked_at);
  // טוקן שנוצר לפני T43 לא קיבל jobs:write, וטוקנים קיימים לא משודרגים: כדי לשלוח משרות יוצרים טוקן חדש
  const canSendJobs = (token.scopes || []).includes('jobs:write');
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-1 py-3 border-t border-line first:border-t-0">
      <div className="flex-1 min-w-48 flex flex-col gap-0.5">
        <span className="flex items-center gap-2">
          <span className="font-semibold truncate" dir="auto">{token.name}</span>
          <span className={`text-xs font-semibold rounded-full px-2 leading-5 ${revoked ? 'bg-danger-soft text-danger' : 'bg-go-soft text-go'}`}>
            {revoked ? 'מבוטל' : 'פעיל'}
          </span>
        </span>
        <span className="text-xs text-ink-3 num">
          <bdi dir="ltr" className="font-mono">{token.token_prefix}…</bdi>
          {' · '}נוצר {relativeTime(token.created_at, now) || '—'}
          {' · '}{token.last_used_at ? `שימוש אחרון ${relativeTime(token.last_used_at, now)}` : 'לא נעשה שימוש'}
        </span>
        {!revoked && !canSendJobs && (
          <span className="text-xs text-warn">טוקן ישן: לא יכול לשלוח משרות. כדי לשלוח משרות, צור טוקן חדש.</span>
        )}
      </div>
      {!revoked && <Button size="sm" variant="ghost" className="!text-danger" onClick={() => onRevoke(token)}>ביטול</Button>}
    </li>
  );
};

const AgentConnect = () => {
  const [tokens, setTokens] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(false);
  const [name, setName] = useState('Manus');
  const [creating, setCreating] = useState(false);
  const [created, setCreated] = useState(null); // נשמר בזיכרון בלבד: מוצג פעם אחת
  const [error, setError] = useState(null);
  const [criteria, setCriteria] = useState('');
  const [confirm, confirmElement] = useConfirm();
  const now = Date.now();
  const instructionsUrl = `${agentApiBase()}/instructions`;
  const manusNote = `Read ${instructionsUrl} before using this API. Send the secret as: Authorization: Bearer <JOBMATCH_AGENT_TOKEN>.`;

  const load = useCallback(() => taskService.listAgentTokens()
    .then((list) => { setTokens(list); setLoadError(false); })
    .catch((e) => { console.error('Error loading agent tokens:', describeError(e)); setLoadError(true); })
    .finally(() => setLoading(false)), []);

  useEffect(() => { load(); }, [load]);

  const onCreate = async (e) => {
    e.preventDefault();
    setCreating(true);
    setError(null);
    try {
      const result = await taskService.createAgentToken(name.trim() || 'Manus');
      setCreated(result);
      await load();
    } catch (err) {
      console.error('Error creating agent token:', describeError(err));
      setError('יצירת הטוקן נכשלה. בדוק שהשרת פועל ונסה שוב.');
    } finally {
      setCreating(false);
    }
  };

  const onRevoke = async (token) => {
    const ok = await confirm({
      title: `ביטול הטוקן "${token.name}"`,
      body: 'הסוכן שמשתמש בטוקן הזה יקבל שגיאת הרשאה מיד ולא יוכל לקרוא או לעדכן הגשות או לשלוח משרות. אי אפשר לבטל את הביטול, אבל אפשר ליצור טוקן חדש.',
      confirmLabel: 'ביטול הטוקן',
      danger: true,
    });
    if (!ok) return;
    try {
      await taskService.revokeAgentToken(token.id);
      if (created?.id === token.id) setCreated(null);
      await load();
    } catch (err) {
      console.error('Error revoking agent token:', describeError(err));
      setError('הביטול נכשל. נסה שוב.');
    }
  };

  return (
    <section aria-labelledby="agent-h" className="bg-surface rounded-lg shadow-[0_0_0_1px_var(--line)] px-5 max-sm:px-4 py-4 flex flex-col gap-4">
      <div className="flex flex-col gap-1">
        <h2 id="agent-h" className="text-[15px] font-bold inline-flex items-center gap-2"><Bot size={17} aria-hidden />חיבור סוכן</h2>
        <p className="text-[13px] text-ink-2 leading-relaxed">
          Manus הוא סוכן AI שמחובר לג׳ימייל שלך. עם טוקן הוא יכול לקרוא את רשימת ההגשות שלך ולעדכן סטטוס לפי תשובות במייל (שיחה, ראיון, דחייה),
          ולשלוח משרות ל-JobMatch: קישורים שאתה שולח לו, ומשרות שהוא מוצא בעצמו לפי הקריטריונים שתגדיר לו (עד 50 ביממה).
          הטוקן לא נותן לו שום דבר אחר: לא קורות חיים, לא פרופיל, לא ניתוחים ולא מחיקה של משרות.
        </p>
      </div>

      <form onSubmit={onCreate} className="flex flex-wrap items-end gap-2">
        <label className="flex flex-col gap-1 flex-1 min-w-44">
          <span className="text-xs font-semibold text-ink-2">שם הטוקן</span>
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            maxLength={60}
            dir="auto"
            className="h-10 touch:h-11 rounded-md border border-line-strong bg-surface px-3 text-[15px] focus:outline-2 focus:outline-accent focus:outline-offset-1"
          />
        </label>
        <Button type="submit" variant="primary" disabled={creating}>
          {creating ? <><Loader2 size={16} className="animate-spin" aria-hidden />יוצר…</> : <><KeyRound size={16} aria-hidden />יצירת טוקן</>}
        </Button>
      </form>

      {error && <p role="alert" className="text-[13px] text-danger font-medium inline-flex items-center gap-1.5"><AlertCircle size={15} aria-hidden />{error}</p>}

      {created && (
        <div role="status" className="flex flex-col gap-3 rounded-md bg-warn-soft p-3.5">
          <p className="text-[13px] font-semibold text-warn inline-flex items-start gap-1.5">
            <TriangleAlert size={15} className="mt-0.5 shrink-0" aria-hidden />
            הטוקן "{created.name}" נוצר. זו הפעם היחידה שהוא מוצג: העתק אותו עכשיו, הוא לא יוצג שוב.
          </p>
          <CopyField label="הטוקן" value={created.token} />
          <div className="flex flex-col gap-3 border-t border-line pt-3">
            <h3 className="text-[13px] font-bold">מה להגדיר ב-Manus</h3>
            <CopyField label="Name" value="JobMatch" />
            <CopyField label="Secret name" value="JOBMATCH_AGENT_TOKEN" />
            <CopyField label="Secret value" value={created.token} shown="הטוקן שמוצג למעלה (הכפתור מעתיק אותו)" />
            <CopyField label="Note" value={manusNote} multiline />
          </div>
          <div className="flex flex-col gap-1.5 border-t border-line pt-3">
            <h3 className="text-[13px] font-bold">משימה לדוגמה ל-Manus</h3>
            <CopyField label="Task" value={SAMPLE_TASK} multiline />
          </div>
          <div className="flex flex-col gap-2 border-t border-line pt-3">
            <h3 className="text-[13px] font-bold">משימה לדוגמה: חיפוש משרות ביוזמת הסוכן</h3>
            <label className="flex flex-col gap-1">
              <span className="text-xs font-semibold text-ink-2">הקריטריונים שלך (נכנסים לסוף המשימה)</span>
              <textarea
                value={criteria}
                onChange={(e) => setCriteria(e.target.value)}
                rows={3}
                maxLength={1000}
                dir="auto"
                placeholder="למשל: מפתח/ת Backend, Python, 2-4 שנות ניסיון, מרכז או היברידי, בלי משרות ניהול"
                className="rounded-md border border-line-strong bg-surface px-3 py-2 text-[15px] leading-relaxed resize-none focus:outline-2 focus:outline-accent focus:outline-offset-1"
              />
            </label>
            <CopyField label="Task" value={searchTask(criteria)} multiline />
            <p className="text-xs text-ink-3">קישור שתשלח ל-Manus בצ׳אט הוא יעביר ל-JobMatch לפי ההוראות, בלי משימה נפרדת.</p>
          </div>
          <div><Button size="sm" variant="ghost" onClick={() => setCreated(null)}>סיימתי, להסתיר</Button></div>
        </div>
      )}

      {!created && (
        <div className="flex flex-col gap-2">
          <CopyField label="קישור ההוראות ל-Manus" value={instructionsUrl} />
          <p className="text-xs text-ink-3">הטוקן מוצג רק ביצירה. אם איבדת אותו, צור טוקן חדש ובטל את הישן.</p>
        </div>
      )}

      <div>
        <h3 className="text-xs font-semibold text-ink-2 mb-1">טוקנים</h3>
        {loading ? (
          <div className="skeleton h-14 rounded-md" aria-hidden />
        ) : loadError ? (
          <p role="alert" className="text-[13px] text-danger inline-flex items-center gap-2">
            <AlertCircle size={15} aria-hidden />לא הצלחתי לטעון את הטוקנים.
            <Button size="sm" variant="secondary" onClick={load}>נסה שוב</Button>
          </p>
        ) : tokens.length === 0 ? (
          <p className="text-[13px] text-ink-3 py-2">אין טוקנים עדיין.</p>
        ) : (
          <ul>{tokens.map((t) => <TokenRow key={t.id} token={t} now={now} onRevoke={onRevoke} />)}</ul>
        )}
      </div>
      {confirmElement}
    </section>
  );
};

export default AgentConnect;
