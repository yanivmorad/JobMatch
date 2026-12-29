import React, { useState } from 'react';
import { ChevronDown, ExternalLink, RefreshCw } from 'lucide-react';
import Button from '../ui/Button';
import { MetaLine } from '../ui/Meta';
import { taskService } from '../../services/taskService';
import { describeError } from '../../utils/errorLog';
import { discoveryError, skipView } from '../../utils/discovery';

const SkippedRow = ({ pick }) => {
  const { why, detail } = skipView(pick);
  return (
    <li className="border-t border-line first:border-t-0 flex items-center gap-3 px-4 max-sm:pe-3 py-3">
      <span className="flex-1 min-w-0 flex flex-col">
        <span className="font-semibold leading-snug"><bdi>{pick.title}</bdi></span>
        <MetaLine wrap className="text-[13px] text-ink-2" items={[pick.company, pick.location]} />
        <span className="text-[13px] mt-0.5">{why}{detail && <>: <bdi className="text-ink-2">{detail}</bdi></>}</span>
      </span>
      <Button size="sm" variant="ghost" href={pick.url} aria-label={`לאתר המשרה: ${pick.title}`}>לאתר<ExternalLink size={14} aria-hidden /></Button>
    </li>
  );
};

// "למה לא נבחרו": נטען רק כשפותחים. אחרי חיפוש הרכיב נבנה מחדש (key), והרשימה נטענת שוב
const SkippedPicks = () => {
  const [open, setOpen] = useState(false);
  const [state, setState] = useState({ status: 'idle', items: [], error: null });

  const load = async () => {
    setState({ status: 'loading', items: [], error: null });
    try {
      const all = await taskService.getDiscoveryPicks({ includeSkipped: true });
      setState({ status: 'ready', items: all.filter((p) => p.state !== 'selected'), error: null });
    } catch (err) {
      console.error('Skipped picks failed', describeError(err));
      setState({ status: 'error', items: [], error: discoveryError(err).message });
    }
  };
  const toggle = () => {
    if (!open && state.status !== 'ready') load();
    setOpen(!open);
  };

  return (
    <section className="flex flex-col gap-2">
      <button type="button" onClick={toggle} aria-expanded={open} aria-controls="skipped-list" className="self-start h-9 touch:h-11 px-2 -mx-2 inline-flex items-center gap-1.5 rounded-md text-sm font-semibold text-ink-2 hover:text-ink hover:bg-hover">
        <ChevronDown size={16} className={`transition-transform ${open ? 'rotate-180' : ''}`} aria-hidden />למה לא נבחרו
      </button>
      {open && (
        <div id="skipped-list">
          {state.status === 'loading' && <div className="skeleton h-24 rounded-lg" role="status" aria-label="טוען" />}
          {state.status === 'error' && (
            <div role="alert" className="flex flex-wrap items-center gap-3 text-[13px] text-ink-2">
              {state.error}<Button size="sm" onClick={load}><RefreshCw size={14} aria-hidden />נסה שוב</Button>
            </div>
          )}
          {state.status === 'ready' && (state.items.length ? (
            <ul className="state-fade bg-surface rounded-lg shadow-[0_0_0_1px_var(--line)] overflow-hidden">
              {state.items.map((p) => <SkippedRow key={p.id} pick={p} />)}
            </ul>
          ) : <p className="text-[13px] text-ink-2">כל מה שעבר את הסינון נבחר.</p>)}
        </div>
      )}
    </section>
  );
};

export default SkippedPicks;
