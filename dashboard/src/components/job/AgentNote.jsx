import React from 'react';
import { Bot } from 'lucide-react';
import { relativeTime } from '../../utils/jobView';

// הערה של סוכן חיצוני (Manus) בעדכון סטטוס להגשה (agent_note). מתאפסת בשינוי ידני. למה הסוכן שלח
// את המשרה (agent_reason, T44) מוצג בנפרד ב-AgentReason.
// תג "הערת סוכן" + זמן יחסי + ההערה.
// ההערה היא טקסט (React מבריח HTML). compact: שורה אחת מקוצרת (שורת הגשה); אחרת מלאה (דף המשרה).
const AgentNote = ({ job, now, compact = false }) => {
  if (!job?.agent_note) return null;
  const when = relativeTime(job.agent_updated_at, now);
  return (
    <div className={`flex flex-col gap-1 rounded-md bg-accent-soft px-2.5 py-1.5 ${compact ? '' : 'py-2.5 px-3'}`} data-testid="agent-note">
      <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-accent">
        <Bot size={13} aria-hidden />הערת סוכן{when && <span className="font-normal text-ink-2">· {when}</span>}
      </span>
      <span dir="auto" className={`text-[13px] text-ink-2 leading-[1.45] ${compact ? 'line-clamp-2' : 'whitespace-pre-wrap break-words'}`}>
        {job.agent_note}
      </span>
    </div>
  );
};

export default AgentNote;
