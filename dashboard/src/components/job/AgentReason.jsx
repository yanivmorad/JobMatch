import React from 'react';
import { Bot } from 'lucide-react';

// למה הסוכן (Manus) שלח את המשרה (T44, agent_reason): ההערה מ-POST /agent/v1/jobs, נשמרת לתמיד.
// בנפרד מ-AgentNote ("הערת סוכן" = עדכון סטטוס, שמתאפס בשינוי ידני). בלוק שקט: בלי צבע מבטא.
// ההסבר הוא טקסט (React מבריח HTML).
const AgentReason = ({ job }) => {
  if (!job?.agent_reason) return null;
  return (
    <section aria-label="למה הסוכן שלח את המשרה" className="flex flex-col gap-1 rounded-md bg-sunken px-3 py-2.5" data-testid="agent-reason">
      <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-ink-2">
        <Bot size={13} aria-hidden />למה הסוכן שלח את המשרה
      </span>
      <span dir="auto" className="text-[13px] text-ink-2 leading-[1.45] whitespace-pre-wrap break-words">
        {job.agent_reason}
      </span>
    </section>
  );
};

// סימון קטן בכרטיס: המשרה הגיעה מהסוכן (יש לה agent_reason). ההסבר המלא בדף המשרה.
export const AgentSentMark = ({ job }) => {
  if (!job?.agent_reason) return null;
  return (
    <span className="self-start inline-flex items-center gap-1 text-xs text-ink-3" title={job.agent_reason} data-testid="agent-sent-mark">
      <Bot size={12} aria-hidden />נשלחה ע״י הסוכן
    </span>
  );
};

export default AgentReason;
