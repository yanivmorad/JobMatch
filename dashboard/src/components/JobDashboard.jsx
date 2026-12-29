import React, { useEffect, useRef, useState } from 'react';
import { RefreshCw, Settings2, WifiOff } from 'lucide-react';
import { Rail, BottomNav } from './layout/Navigation';
import { TABS } from '../constants/navigation';
import TopBar from './layout/TopBar';
import OverviewScreen from './screens/OverviewScreen';
import ReviewScreen from './screens/ReviewScreen';
import IntakeScreen from './screens/IntakeScreen';
import PicksScreen from './screens/PicksScreen';
import ApplicationsScreen from './screens/ApplicationsScreen';
import ArchiveScreen from './screens/ArchiveScreen';
import ProfileScreen from './screens/ProfileScreen';
import RunMini from './run/RunMini';
import JobPage from './job/JobPage';
import Button from './ui/Button';
import { Notice, ToastProvider } from './ui/Feedback';
import { useToast } from '../hooks/useToast';
import { useNavigation } from '../hooks/useNavigation';
import { useKeyboardInset } from '../hooks/useKeyboardInset';
import { useIsDesktop } from '../hooks/useMediaQuery';
import { taskService } from '../services/taskService';
import { isFailed, isInPipeline, isProcessing } from '../constants/jobStatus';
import { AUTO_ARCHIVE_STATUSES } from '../constants/statusConfig';
import { currentRun, pollDelay, shouldRefetch } from '../utils/queueView';
import { actionErrorMessage, deleteAllowingNotFound, isNotFound } from '../utils/apiErrors';
import { describeError } from '../utils/errorLog';
import { verdictOf, relativeTime, sortForReview } from '../utils/jobView';
import { findJob } from '../utils/jobRoute';
import { isInFeed } from '../utils/feed';
import { isApplication, isInArchive, isOpen } from '../utils/applications';
import { discoveryError, isOpenPick } from '../utils/discovery';
import { rootTab } from '../utils/navRoute';
import { DEV_SERVER_COMMAND, connectionErrorHint } from '../utils/screenView';
import { aiPauseText } from '../utils/aiPause';

// משרות שממתינות לניתוח בזמן שה-AI מושהה (מכסה או עומס): בלי ההסבר הזה הן נראות "תקועות"
const AiPauseNotice = ({ pausedUntil, reason, waiting }) => {
  if (!pausedUntil || waiting === 0) return null;
  const until = new Date(pausedUntil).toLocaleString('he-IL', { weekday: 'short', hour: '2-digit', minute: '2-digit' });
  return (
    <Notice tone="warn">
      <strong className="font-semibold">הניתוח מושהה עד {until}.</strong>{' '}
      {aiPauseText(reason, waiting)}
    </Notice>
  );
};

const byRecent = (a, b) => new Date(b.analyzed_at || b.created_at) - new Date(a.analyzed_at || a.created_at);

const Dashboard = () => {
  const toast = useToast();
  const [jobs, setJobs] = useState([]);
  // loading -> ready, או error אם הטעינה הראשונה נכשלה (קודם: "אין משרות" בזמן טעינה)
  const [loadState, setLoadState] = useState('loading');
  // הבדיקה האחרונה מול השרת נכשלה: מציגים את הנתונים האחרונים עם הודעה
  const [offline, setOffline] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  // המסך הפעיל ודף המשרה (T28, T30): ב-hash ובהיסטוריה, כך ש"חזור" של הטלפון עובד כמו באפליקציה.
  // כל מסך פותח משרה דרך openJob; מעבר מסך דרך navigate
  const { activeTab: screen, openId, navigate: goTo, openSub, openJob, closeJob } = useNavigation();
  const activeTab = rootTab(screen); // הלשונית: מסך משנה שייך למסך שמתחתיו (T62)
  useKeyboardInset();
  const isDesktop = useIsDesktop();
  // תור ה-AI מחכה למודל (מכסה / עומס) - עד מתי, ולמה
  const [aiPausedUntil, setAiPausedUntil] = useState(null);
  const [aiPauseReason, setAiPauseReason] = useState(null);
  // "עכשיו" של הניטור החי. מתעדכן בכל טעינה / בדיקת תור, לא בזמן render
  const [now, setNow] = useState(() => Date.now());
  const [syncedAt, setSyncedAt] = useState(null);

  // --- 1. שליפת נתונים ---
  // T36: מונה של שינויים מקומיים (עדכון אופטימי, וסיום הקריאה לשרת שלו). רשימה שהבקשה שלה יצאה
  // לפני שינוי כזה כבר לא עדכנית ולא דורסת אותו: אחרת שורה שהוחלט עליה "חוזרת" לרגע עד הרענון
  // הבא (הבהוב). כל שינוי כזה מסתיים ברענון (refreshAfterChange, או fetchJobs אחרי כישלון), כך שהרשימה מתיישרת עם השרת
  const localEdits = useRef(0);
  const setJobsOptimistic = (update) => {
    localEdits.current += 1;
    setJobs(update);
  };
  const refreshAfterChange = () => {
    localEdits.current += 1;
    return fetchJobs();
  };
  const fetchJobs = async () => {
    const editsAtStart = localEdits.current;
    try {
      const data = await taskService.getJobs();
      if (localEdits.current === editsAtStart) setJobs(data);
      const t = Date.now();
      setNow(t);
      setSyncedAt(t);
      setOffline(false);
      setLoadState('ready');
    } catch (err) {
      console.error('Connection Error', describeError(err));
      setOffline(true);
    }
  };

  useEffect(() => {
    let cancelled = false;
    taskService.getJobs()
      .then((data) => {
        if (cancelled) return;
        const t = Date.now();
        setJobs(data);
        setNow(t);
        setSyncedAt(t);
        setLoadState('ready');
      })
      .catch((err) => {
        console.error('Connection Error', describeError(err));
        if (!cancelled) setLoadState('error');
      });
    return () => { cancelled = true; };
  }, []);

  const retryInitialLoad = () => {
    setLoadState('loading');
    fetchJobs().then(() => setLoadState((s) => (s === 'loading' ? 'error' : s)));
  };

  // --- 2. Polling (רענון אוטומטי) ---
  // בקשה קטנה למצב התור (ספירה לפי סטטוס + version), ואת הרשימה המלאה מושכים רק כשמשהו השתנה.
  // רץ תמיד: כל 5 שניות כשיש עיבוד, כל 15 כשאין. כשהטאב מוסתר לא בודקים, וכשחוזרים - מיד.
  const queueVersion = useRef(null);
  const jobsRef = useRef(jobs);
  useEffect(() => { jobsRef.current = jobs; }, [jobs]);
  const fetchJobsRef = useRef(fetchJobs);
  useEffect(() => { fetchJobsRef.current = fetchJobs; });
  const hasProcessing = jobs.some((j) => isProcessing(j.status));

  useEffect(() => {
    let timer = null;
    let stopped = false;

    const tick = async () => {
      clearTimeout(timer);
      if (stopped) return;
      if (!document.hidden) {
        try {
          const snapshot = await taskService.getQueueSnapshot();
          if (stopped) return;
          setAiPausedUntil(snapshot.ai?.paused_until || null);
          setAiPauseReason(snapshot.ai?.reason || null);
          setNow(Date.now());
          setOffline(false);
          if (shouldRefetch(queueVersion.current, snapshot, jobsRef.current)) fetchJobsRef.current();
          else setSyncedAt(Date.now());
          queueVersion.current = snapshot.version;
        } catch (err) {
          console.error('Queue poll failed', describeError(err));
          if (!stopped) setOffline(true);
        }
      }
      if (!stopped) timer = setTimeout(tick, pollDelay(hasProcessing));
    };

    const onVisibilityChange = () => { if (!document.hidden) tick(); };
    document.addEventListener('visibilitychange', onVisibilityChange);
    timer = setTimeout(tick, pollDelay(hasProcessing));
    return () => {
      stopped = true;
      clearTimeout(timer);
      document.removeEventListener('visibilitychange', onVisibilityChange);
    };
  }, [hasProcessing]);

  // --- 3. Actions ---
  const handleCardAction = async (job, action, manualData = null) => {
    const url = job.url;
    setJobsOptimistic((prev) => prev.map((j) => (j.url === url ? {
      ...j,
      user_action: action === 'manual_update' ? j.user_action : action,
      is_archived: action === 'applied' || action === 'ignored',
      application_status: action === 'none' ? 'pending' : j.application_status,
      applied_at: action === 'none' ? null : j.applied_at, // כמו בשרת: אחרת היא עוד נחשבת הגשה עד הרענון
      job_title: manualData?.title || j.job_title,
      company: manualData?.company || j.company,
    } : j)));

    try {
      if (action === 'manual_update') {
        await taskService.updateManualJob({
          url,
          title: manualData.title,
          company: manualData.company,
          description: manualData.description,
        });
      } else {
        await taskService.updateJobAction(url, action);
      }
      // T36: הרענון ברקע. המצב האופטימי כבר מוצג, ולא מחכים לרשימה המלאה כדי להמשיך (החלטה -> המשרה הבאה)
      refreshAfterChange();
      if (action === 'none') toast('המשרה חזרה לרשימת הבדיקה');
      if (action === 'manual_update') toast('נשמר. המשרה נשלחה לניתוח');
      return true;
    } catch (err) {
      console.error('Update Failed:', describeError(err));
      // 404: המשרה כבר לא קיימת. הרענון שאחרי ההודעה מוריד אותה מהרשימה
      toast(actionErrorMessage(err, 'העדכון נכשל. בדוק שהשרת פועל ונסה שוב.'), 'danger');
      await fetchJobs(); // השרת לא השתנה: רשימה שכבר בדרך נכונה גם היא
      return false;
    }
  };

  const handleUpdateApplicationStatus = async (url, newStatus, isArchived = null) => {
    setJobsOptimistic((prev) => prev.map((j) => {
      if (j.url !== url) return j;
      const autoArchived = AUTO_ARCHIVE_STATUSES.includes(newStatus);
      const nextArchived = isArchived !== null ? isArchived : autoArchived;
      return { ...j, application_status: newStatus, is_archived: nextArchived, applied_at: newStatus === 'pending' ? null : j.applied_at };
    }));

    try {
      await taskService.updateApplicationStatus(url, newStatus, isArchived);
      refreshAfterChange(); // ברקע (T36), כמו ב-handleCardAction
      return true;
    } catch (err) {
      console.error('Status Update Failed:', describeError(err));
      toast(actionErrorMessage(err, 'עדכון הסטטוס נכשל. בדוק שהשרת פועל ונסה שוב.'), 'danger');
      await fetchJobs(); // השרת לא השתנה: רשימה שכבר בדרך נכונה גם היא
      return false;
    }
  };

  // האישור נעשה בממשק (דיאלוג) לפני הקריאה הזו.
  // 404 = המשרה כבר לא קיימת: גם זו הצלחה, והכרטיס יורד
  const handleDeleteJob = async (job) => {
    try {
      await deleteAllowingNotFound(() => taskService.deleteJob(job.url));
      setJobsOptimistic((prev) => prev.filter((j) => j.url !== job.url));
      toast('המשרה נמחקה');
      return true;
    } catch (err) {
      console.error('Delete Failed', describeError(err));
      toast('המחיקה נכשלה', 'danger');
      return false;
    }
  };

  // אישור לסוכן להגיש למשרה שהמערכת מצאה (T62). זה לא "הגשתי": הסטטוס לא משתנה
  const handleAgentApproval = async (job, approved) => {
    const set = (value) => setJobsOptimistic((prev) => prev.map((j) => (j.id === job.id ? { ...j, agent_apply_approved: value } : j)));
    set(approved);
    try {
      await taskService.setAgentApproval(job.id, approved);
      refreshAfterChange();
      toast(approved ? 'אישרת. הסוכן יכול להגיש למשרה הזו' : 'האישור בוטל. הסוכן לא יגיש למשרה הזו');
      return true;
    } catch (err) {
      console.error('Agent approval failed', describeError(err));
      set(!approved);
      toast(isNotFound(err) ? actionErrorMessage(err) : discoveryError(err, 'האישור לא נשמר. אפשר לנסות שוב.').message, 'danger');
      await fetchJobs();
      return false;
    }
  };

  const handleRetryJob = async (url) => {
    try {
      await taskService.retryJob(url);
      await fetchJobs();
      toast('המשרה חזרה לתור');
      return true;
    } catch (err) {
      console.error('Retry Failed', describeError(err));
      toast(actionErrorMessage(err, 'לא הצלחתי להחזיר את המשרה לתור'), 'danger');
      // משרה שכבר לא קיימת: מרעננים כדי שהכרטיס שלה ירד
      if (isNotFound(err)) await fetchJobs();
      return false;
    }
  };

  const handleClearHistory = async () => {
    try {
      await taskService.clearHistory();
      await fetchJobs();
      toast('הארכיון נוקה. ההגשות נשמרו');
    } catch (err) {
      console.error('Clear history failed', describeError(err));
      toast('ניקוי הארכיון נכשל', 'danger');
    }
  };

  // --- 4. פילטורים ---
  const s = searchQuery.trim().toLowerCase();
  const filteredJobs = !s ? jobs : jobs.filter((j) => (
    (j.job_title || '').toLowerCase().includes(s) ||
    (j.company || '').toLowerCase().includes(s) ||
    (j.url || '').toLowerCase().includes(s)
  ));

  // בעיבוד + נכשלו
  const pendingJobs = filteredJobs.filter((j) => isInPipeline(j.status));
  // הניטור החי: כל משרה בעיבוד + מה שסיים בשעה האחרונה
  const runJobs = currentRun(filteredJobs, now);
  const allRunJobs = currentRun(jobs, now);

  // הפיד: רק משרות חדשות שעוד לא הוחלט עליהן (T27, כלל אחד ב-utils/feed.js)
  const activeJobs = filteredJobs.filter(isInFeed).sort(byRecent);

  // כל מה שהוגש, גם סגור ובארכיון (T59). הארכיון: רק מה שלא הוגש. כלל אחד ב-utils/applications.js
  const appliedJobs = filteredJobs.filter(isApplication).sort(byRecent);
  const allApplications = jobs.filter(isApplication);
  const openCount = allApplications.filter(isOpen).length;

  const historyJobs = filteredJobs.filter(isInArchive).sort(byRecent);

  const failedCount = jobs.filter((j) => isFailed(j.status)).length;
  const processingCount = jobs.filter((j) => isProcessing(j.status)).length;
  const allActive = jobs.filter(isInFeed);
  const recommendedCount = allActive.filter((j) => verdictOf(j) === 'yes').length;

  const pickCount = jobs.filter(isOpenPick).length;
  const badges = {
    picks: pickCount ? { text: pickCount } : null,
    active: allActive.length ? { text: allActive.length, tone: 'strong' } : null,
    applied: { text: openCount },
    add: failedCount ? { text: `${failedCount} נכשל${failedCount > 1 ? 'ו' : ''}`, tone: 'danger' } : processingCount ? { text: `${processingCount} בעיבוד` } : null,
    history: { text: jobs.filter(isInArchive).length },
  };

  const mainRef = useRef(null);
  const scrollToTop = () => {
    window.scrollTo({ top: 0 });
    if (mainRef.current) mainRef.current.scrollTop = 0;
  };
  // מעבר מסך: גם סוגר משרה פתוחה (הפאנל של "לבדיקה" בדסקטופ). המחסנית ב-utils/navRoute.js
  const navigate = (tab) => {
    goTo(tab);
    scrollToTop();
  };
  const inPickSettings = screen === 'picks_settings';
  const openPickSettings = () => {
    openSub('picks_settings');
    scrollToTop();
  };

  // דף המשרה. בדסקטופ, משרה מהרשימה של "לבדיקה" מוצגת בפאנל של המסך עצמו (רשימה + פרטים)
  const openJobRow = findJob(jobs, openId);
  const shownInReviewPane = isDesktop && activeTab === 'active' && activeJobs.some((j) => j.id === openId);
  // אחרי החלטה מתוך "לבדיקה" (בנייד): ממשיכים למשרה הבאה. ממסך אחר: נשארים בדף ורואים את המצב החדש
  const onPageDecided = (job) => {
    if (activeTab !== 'active') return;
    const order = sortForReview(activeJobs);
    const i = order.findIndex((j) => j.id === job.id);
    const next = order[i + 1] || order[i - 1];
    if (next && next.id !== job.id) openJob(next);
    else closeJob();
  };
  // מחיקה: ב"לבדיקה" onPageDecided ממשיך לבאה; בכל מסך אחר הדף נסגר
  const onPageDelete = async (job) => {
    const ok = await handleDeleteJob(job);
    if (ok && activeTab !== 'active') closeJob();
    return ok;
  };
  // "ביטול" בהודעה שאחרי "הגשתי" / "לא רלוונטי" (T31a): המשרה חוזרת ל-pending (action 'none', כמו
  // "החזרה לבדיקה" בארכיון). אם דף משרה עדיין פתוח (בלבדיקה כבר עברנו לבאה) - חוזרים אליה כדי להחליט שוב.
  // openId נקרא מ-ref: ההודעה נוצרה ב-render קודם
  const openIdRef = useRef(openId);
  useEffect(() => { openIdRef.current = openId; });
  const undoDecision = async (job) => {
    const ok = await handleCardAction(job, 'none');
    if (ok && openIdRef.current !== null && openIdRef.current !== job.id) openJob(job);
  };
  // "החזרה לבדיקה" מהארכיון: הדף נסגר וחוזרים לארכיון
  const onPageAction = async (job, action, data) => {
    const ok = await handleCardAction(job, action, data);
    if (ok && action === 'none' && job.is_archived) closeJob();
    return ok;
  };

  const syncedLabel = syncedAt ? `עודכן ${relativeTime(syncedAt, now)}` : '';
  const filtered = s ? ` · מסונן לפי "${searchQuery.trim()}"` : '';
  const subtitles = {
    dashboard: `${syncedLabel}${hasProcessing ? ' · מתעדכן כל 5 שניות' : ''}`,
    active: `${activeJobs.length} משרות מחכות להחלטה${recommendedCount ? ` · ${recommendedCount} מומלצות להגשה` : ''}${filtered}`,
    picks: inPickSettings ? 'מה לחפש, איפה ובאילו חברות' : 'משרות שהמערכת מצאה ובחרה לך',
    applied: s ? `${appliedJobs.length === 1 ? 'הגשה אחת' : `${appliedJobs.length} הגשות`}${filtered}` : `${openCount} פתוחות מתוך ${allApplications.length} הגשות`,
    add: 'מדביקים הודעות או קישורים. המערכת מוצאת את המשרות ומנתחת כל אחת מהן.',
    history: `משרות שלא הגשת אליהן. אפשר להחזיר כל אחת לבדיקה.${filtered}`,
    profile: 'על זה הניתוח נשען. שינוי משפיע רק על משרות שינותחו מעכשיו.',
  };
  const tab = TABS.find((t) => t.id === activeTab);

  const screenProps = { now, loading: loadState === 'loading' };

  return (
    <div className="min-h-dvh lg:h-dvh lg:overflow-hidden flex bg-page text-ink" dir="rtl">
      {/* פוקוס לתוכן בלי לשנות את ה-hash: "#main" היה מוסיף רשומה להיסטוריה, וה-hash שייך לניווט (T30) */}
      <a
        href="#main"
        onClick={(e) => { e.preventDefault(); mainRef.current?.focus(); }}
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:start-2 focus:z-[200] focus:bg-surface focus:px-3 focus:py-2 focus:rounded-md"
      >דילוג לתוכן</a>
      <Rail
        activeTab={activeTab}
        onNavigate={navigate}
        badges={badges}
        footer={<RunMini runJobs={allRunJobs} onOpen={() => navigate('add')} />}
      />
      <div className="flex-1 min-w-0 flex flex-col px-safe pb-[calc(var(--bottom-nav-h)+var(--safe-bottom))] lg:pb-0 lg:h-dvh">
        <TopBar
          title={inPickSettings ? 'הגדרות החיפוש' : tab.label}
          onBack={inPickSettings ? closeJob : null}
          actions={activeTab === 'picks' && !inPickSettings && (
            <Button size="icon" onClick={openPickSettings} aria-label="הגדרות החיפוש" title="הגדרות החיפוש"><Settings2 size={18} aria-hidden /></Button>
          )}
          subtitle={subtitles[activeTab]}
          searchQuery={searchQuery}
          setSearchQuery={setSearchQuery}
          showSearch={!['add', 'profile', 'dashboard', 'picks'].includes(activeTab)}
          onAdd={activeTab !== 'add' ? () => navigate('add') : null}
        />
        {offline && loadState === 'ready' && (
          <Notice
            tone="danger"
            role="alert"
            action={<Button size="sm" variant="secondary" onClick={fetchJobs}>נסה עכשיו</Button>}
          >
            אין חיבור לשרת. מוצגים הנתונים האחרונים{syncedAt ? ` (${relativeTime(syncedAt, now)})` : ''}, והבדיקה חוזרת אוטומטית.
          </Notice>
        )}
        <AiPauseNotice pausedUntil={aiPausedUntil} reason={aiPauseReason} waiting={jobs.filter((j) => j.status === 'WAITING_FOR_AI').length} />

        <main id="main" ref={mainRef} tabIndex={-1} className="flex-1 min-h-0 flex flex-col lg:overflow-y-auto focus:outline-none">
          {loadState === 'error' ? (
            <div className="flex-1 flex flex-col items-center justify-center text-center gap-3 px-6 py-16">
              <span className="size-12 rounded-full bg-danger-soft text-danger inline-flex items-center justify-center"><WifiOff size={22} aria-hidden /></span>
              <h2 className="text-[17px] font-bold">אין חיבור לשרת</h2>
              <p className="text-ink-2 max-w-[44ch]">הדשבורד לא הצליח לטעון משרות. {connectionErrorHint(import.meta.env.DEV)}{import.meta.env.DEV && <> <bdi dir="ltr" className="font-mono text-[13px]">{DEV_SERVER_COMMAND}</bdi></>}</p>
              <Button variant="primary" onClick={retryInitialLoad}><RefreshCw size={16} aria-hidden />נסה שוב</Button>
            </div>
          ) : (
            <>
              {activeTab === 'dashboard' && (
                <OverviewScreen
                  {...screenProps}
                  jobs={jobs}
                  activeJobs={allActive}
                  runJobs={allRunJobs}
                  failedCount={failedCount}
                  onNavigate={navigate}
                  onOpenJob={openJob}
                />
              )}
              {activeTab === 'active' && (
                <ReviewScreen
                  {...screenProps}
                  jobs={activeJobs}
                  openId={openId}
                  onOpenJob={openJob}
                  onCloseJob={closeJob}
                  onAction={handleCardAction}
                  onDelete={handleDeleteJob}
                  onUpdateStatus={handleUpdateApplicationStatus}
                  onRetry={handleRetryJob}
                  onUndo={undoDecision}
                  onAgentApproval={handleAgentApproval}
                  onNavigate={navigate}
                  searching={Boolean(s)}
                />
              )}
              {activeTab === 'add' && (
                <IntakeScreen
                  {...screenProps}
                  jobs={jobs}
                  pendingJobs={pendingJobs}
                  runJobs={runJobs}
                  onJobAdded={fetchJobs}
                  onOpenJob={openJob}
                />
              )}
              {activeTab === 'picks' && (
                <PicksScreen
                  view={inPickSettings ? 'settings' : 'picks'}
                  jobs={jobs}
                  now={now}
                  onOpenJob={openJob}
                  onSettings={openPickSettings}
                  onNavigate={navigate}
                  onNewJobs={fetchJobs}
                />
              )}
              {activeTab === 'applied' && (
                <ApplicationsScreen
                  {...screenProps}
                  jobs={appliedJobs}
                  allJobs={jobs}
                  applications={allApplications}
                  onUpdateStatus={handleUpdateApplicationStatus}
                  onOpenJob={openJob}
                  onNavigate={navigate}
                  searching={Boolean(s)}
                />
              )}
              {activeTab === 'history' && (
                <ArchiveScreen
                  {...screenProps}
                  jobs={historyJobs}
                  onRestore={handleCardAction}
                  onUpdateStatus={handleUpdateApplicationStatus}
                  onOpenJob={openJob}
                  onClearHistory={handleClearHistory}
                  searching={Boolean(s)}
                />
              )}
              {activeTab === 'profile' && <ProfileScreen />}
            </>
          )}
        </main>
      </div>
      <BottomNav activeTab={activeTab} onNavigate={navigate} badges={badges} />
      <JobPage
        open={openId !== null && !shownInReviewPane}
        job={openJobRow}
        loading={loadState === 'loading'}
        onClose={closeJob}
        onAction={onPageAction}
        onDelete={onPageDelete}
        onUpdateStatus={handleUpdateApplicationStatus}
        onRetry={handleRetryJob}
        onUndo={undoDecision}
        onAgentApproval={handleAgentApproval}
        onDecided={onPageDecided}
      />
    </div>
  );
};

const JobDashboard = () => (
  <ToastProvider>
    <Dashboard />
  </ToastProvider>
);

export default JobDashboard;
