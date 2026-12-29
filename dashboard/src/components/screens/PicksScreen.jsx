import React, { useState } from 'react';
import { RefreshCw, SearchX, Star } from 'lucide-react';
import Button from '../ui/Button';
import FilterPill, { FilterBar } from '../ui/FilterPill';
import { EmptyState } from '../ui/Feedback';
import DiscoverySettings from '../discovery/DiscoverySettings';
import PickCard from '../discovery/PickCard';
import RunStatus from '../discovery/RunStatus';
import SetupWizard from '../discovery/SetupWizard';
import SkippedPicks from '../discovery/SkippedPicks';
import { useDiscovery } from '../../hooks/useDiscovery';
import { PICK_FILTERS, matchesPickFilter, needsSetup, pickViews } from '../../utils/discovery';

const Loading = () => (
  <div className="px-7 max-sm:px-4 py-5 max-sm:py-4 flex flex-col gap-4" role="status" aria-label="טוען">
    <div className="skeleton h-24 rounded-lg" />
    <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
      {[0, 1, 2].map((i) => <div key={i} className="skeleton h-48 rounded-xl" />)}
    </div>
  </div>
);

const Failed = ({ message, onRetry }) => (
  <EmptyState icon={SearchX} title="אי אפשר להציג את הנבחרות" className="flex-1" action={<Button onClick={onRetry}><RefreshCw size={16} aria-hidden />נסה שוב</Button>}>
    {message}
  </EmptyState>
);

const Picks = ({ picks, jobs, overview, now, onOpenJob, onSettings, onReload }) => {
  const [filter, setFilter] = useState('all');
  if (picks.status === 'loading') return <div className="skeleton h-48 rounded-xl" role="status" aria-label="טוען" />;
  if (picks.status === 'error') return <Failed message={picks.error.message} onRetry={onReload} />;
  const views = pickViews(picks.items, jobs);
  if (!views.length) {
    return overview.running ? null : (
      <EmptyState icon={Star} title="עוד לא נבחרו משרות" action={<Button onClick={onSettings}>להגדרות החיפוש</Button>}>
        {overview.last_run ? 'אף משרה לא התאימה בינתיים. אפשר להוסיף חברות או כיוונים, או לחכות לחיפוש הבא.' : 'אחרי החיפוש הראשון המשרות יופיעו כאן.'}
      </EmptyState>
    );
  }
  const shown = views.filter((v) => matchesPickFilter(v, filter));
  return (
    <>
      <FilterBar label="סינון לעומת התפקיד היום">
        {PICK_FILTERS.map((f) => (
          <FilterPill key={f.id} label={f.label} count={views.filter((v) => matchesPickFilter(v, f.id)).length} active={filter === f.id} onClick={() => setFilter(f.id)} />
        ))}
      </FilterBar>
      {shown.length ? (
        <ul className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {shown.map((v) => <li key={v.id}><PickCard view={v} now={now} onOpen={onOpenJob} /></li>)}
        </ul>
      ) : <EmptyState icon={SearchX} title="אין נבחרות בסינון הזה" action={<Button onClick={() => setFilter('all')}>הצגת הכל</Button>} />}
    </>
  );
};

// נבחרות (T62): מעט משרות שהמערכת מצאה בלוחות של חברות, להשוואה ולהחלטה. view="settings" = מסך המשנה.
// לחיצה על משרה פותחת את דף המשרה המשותף (onOpenJob, T28)
const PicksScreen = ({ view, jobs, now, onOpenJob, onSettings, onNavigate, onNewJobs }) => {
  const d = useDiscovery({ onNewJobs });
  const { status, data, error } = d.overview;
  // ההפעלה הראשונה נשארת פתוחה עד "מצא משרות", גם אחרי שלא חסר כלום
  const [setup, setSetup] = useState(false);
  if (!setup && needsSetup(data)) setSetup(true);
  if (setup && view === 'settings' && !needsSetup(data)) setSetup(false); // הושלמה דרך ההגדרות

  if (status === 'loading') return <Loading />;
  if (status === 'error') return <Failed message={error.message} onRetry={d.reload} />;

  const profile = () => onNavigate('profile');
  if (view === 'settings') {
    return (
      <DiscoverySettings
        overview={data} now={now} onSave={d.save} onSuggest={d.suggestRoles} onAddCompany={d.addCompany}
        onSetActive={d.setCompanyActive} onRemoveCompany={d.removeCompany} onProfile={profile}
      />
    );
  }
  if (setup) {
    return (
      <SetupWizard
        overview={data} now={now} runError={d.runError} onSave={d.save} onSuggest={d.suggestRoles} onAddCompany={d.addCompany}
        onRun={d.run} onDone={() => setSetup(false)} onProfile={profile}
      />
    );
  }
  return (
    <div className="px-7 max-sm:px-4 py-5 max-sm:py-4 flex flex-col gap-4">
      <RunStatus overview={data} now={now} runError={d.runError} onRun={d.run} onEnable={() => d.save({ enabled: true })} onSettings={onSettings} />
      <Picks picks={d.picks} jobs={jobs} overview={data} now={now} onOpenJob={onOpenJob} onSettings={onSettings} onReload={d.reload} />
      {d.picks.status === 'ready' && data.last_run && <SkippedPicks key={data.last_run.finished_at} />}
    </div>
  );
};

export default PicksScreen;
