import React, { useState } from 'react';
import { Bot, Loader2 } from 'lucide-react';
import Button from '../ui/Button';
import { isApplication } from '../../utils/applications';

// משרה שהמערכת מצאה (T62): הסוכן מגיש רק אחרי אישור, וזה לא "הגשתי". מוצג עד שמגישים, אחרי שהניתוח
// הסתיים. משרה שסומנה "לא רלוונטי" אחרי אישור: האישור עדיין מוצג, כדי שאפשר יהיה לבטל אותו
const AgentApproval = ({ job, onApprove }) => {
  const [busy, setBusy] = useState(false);
  const approved = Boolean(job.agent_apply_approved);
  const waiting = !job.is_archived && (!job.application_status || job.application_status === 'pending');
  if (!job.is_discovery || isApplication(job) || (!approved && (!waiting || job.status !== 'COMPLETED'))) return null;

  const set = async (value) => {
    setBusy(true);
    await onApprove(job, value);
    setBusy(false);
  };
  return (
    <section aria-labelledby="agent-apply-h" className={`flex flex-col gap-3 rounded-lg p-4 ${approved ? 'bg-accent-soft' : 'bg-sunken'}`} data-testid="agent-approval">
      <div className="flex flex-col gap-1">
        <h3 id="agent-apply-h" className="text-sm font-bold flex items-center gap-2">
          <Bot size={16} aria-hidden />{approved ? 'אישרת לסוכן להגיש' : 'להגיש דרך הסוכן?'}
        </h3>
        <p className="text-[13px] text-ink-2 leading-relaxed" aria-live="polite">
          {approved
            ? 'עוד לא הוגש. כשהסוכן יגיש, המשרה תעבור להגשות. עד אז אפשר לבטל.'
            : 'המערכת מצאה את המשרה הזו, ולכן הסוכן לא יגיש אליה בלי אישור שלך. האישור לא מסמן שהגשת.'}
        </p>
      </div>
      <Button variant={approved ? 'secondary' : 'accent'} className="self-start max-sm:self-stretch justify-center" onClick={() => set(!approved)} disabled={busy}>
        {busy && <Loader2 size={16} className="animate-spin" aria-hidden />}
        {approved ? 'ביטול האישור' : 'לאשר לסוכן להגיש'}
      </Button>
    </section>
  );
};

export default AgentApproval;
