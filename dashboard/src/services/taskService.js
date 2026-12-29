
import axios from 'axios';

// כתובת השרת: VITE_API_URL בזמן build. בלי הגדרה - בפיתוח (vite dev) השרת המקומי,
// ובבנייה לייצור אותה כתובת שממנה הדשבורד נטען (השרת מגיש את הדשבורד בעצמו).
const API_ORIGIN = import.meta.env.VITE_API_URL ?? (import.meta.env.DEV ? 'http://localhost:8000' : '');
const API_BASE_URL = `${API_ORIGIN.replace(/\/$/, '')}/api`;

// הטוקן של ה-API (API_TOKEN בשרת) נשמר בדפדפן הזה בלבד - לא נבנה לתוך ה-JS
const TOKEN_KEY = 'jobmatch_api_token';
export const getApiToken = () => {
  try { return localStorage.getItem(TOKEN_KEY) || ''; } catch { return ''; }
};
export const setApiToken = (token) => {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch { /* מצב פרטי / אחסון חסום - הטוקן יחזיק עד רענון */ }
  memoryToken = token || '';
};
let memoryToken = getApiToken();

// אירוע גלובלי כשהשרת דוחה את הטוקן - App מציג מסך הזנת טוקן
export const UNAUTHORIZED_EVENT = 'jobmatch:unauthorized';

const apiClient = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    'Content-Type': 'application/json',
  },
});

apiClient.interceptors.request.use(request => {
  if (memoryToken) request.headers.Authorization = `Bearer ${memoryToken}`;
  return request;
});

apiClient.interceptors.response.use(
  response => response,
  error => {
    if (error.response?.status === 401) window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
    return Promise.reject(error);
  }
);

// --- לוגים של בקשות ותשובות ---
// הלוגים המפורטים (גוף הבקשה והתשובה: קורות חיים, הודעות גולמיות) רק ב-vite dev.
// ב-build ייצור import.meta.env.DEV הוא false והקוד הזה נמחק מה-bundle (F16).
if (import.meta.env.DEV) {
  apiClient.interceptors.request.use(request => {
    console.groupCollapsed(`🚀 Request: ${request.method.toUpperCase()} ${request.url}`);
    console.log('Payload:', request.data);
    console.log('Params:', request.params);
    console.groupEnd();
    return request;
  });

  apiClient.interceptors.response.use(
    response => {
      console.groupCollapsed(`✅ Response: ${response.config.method.toUpperCase()} ${response.config.url}`);
      console.log('Status:', response.status);
      console.log('Data:', response.data);
      console.groupEnd();
      return response;
    },
    error => {
      console.groupCollapsed(`❌ Error: ${error.config?.method?.toUpperCase()} ${error.config?.url}`);
      console.error('Message:', error.message);
      console.error('Response:', error.response?.data);
      console.groupEnd();
      return Promise.reject(error);
    }
  );
} else {
  // בייצור: שורת שגיאה אחת, בלי גוף הבקשה או התשובה
  apiClient.interceptors.response.use(
    response => response,
    error => {
      const method = error.config?.method?.toUpperCase() ?? '?';
      const status = error.response?.status ?? 'network';
      console.error(`API error: ${method} ${error.config?.url ?? '?'} -> ${status}`);
      return Promise.reject(error);
    }
  );
}

export const taskService = {
  // --- Jobs Methods ---
  
  // שליפת כל המשרות, לרשימות. קלה: בלי full_description, formatted_message ו-job_summary_hebrew
  getJobs: async () => {
    const response = await apiClient.get('/results');
    return response.data;
  },

  // משרה אחת, מלאה (כולל מה ש-getJobs לא מחזיר) - למסך הפרטים. לא קיימת -> 404 (isNotFound)
  // events: היסטוריית סטטוס ההגשה, מהישן לחדש [{ from_status, to_status, score, source, created_at }]
  getJob: async (jobId) => {
    const response = await apiClient.get(`/jobs/${jobId}`);
    return response.data;
  },

  // מצב התור בבקשה קטנה (ספירה לפי סטטוס + version) - ל-polling בזמן עיבוד
  getQueueSnapshot: async () => {
    const response = await apiClient.get('/jobs/queue');
    return response.data;
  },

  // הוספת משרות חדשות (URLs)
  addJobUrls: async (urls) => {
    const response = await apiClient.post('/jobs/url', { urls });
    return response.data;
  },

  // טקסט גולמי (הודעות וואטסאפ וכו'): השרת מחלץ את קישורי המשרות ומכניס אותם לתור
  addRawText: async (text) => {
    const response = await apiClient.post('/jobs/raw', { text });
    return response.data;
  },

  // תצוגה מקדימה: אילו קישורים יוכנסו ואילו יסוננו (לא שומר כלום)
  extractLinks: async (text) => {
    const response = await apiClient.post('/jobs/extract-links', { text });
    return response.data;
  },

  // הוספת משרה ידנית (טקסט חופשי) -> { id, url }. originalUrl (לא חובה): הקישור למשרה. נשמר כ-url של
  // המשרה ומוצג כקישור. קישור שכבר קיים -> 409 כמו ב-addJobUrls, קישור שאינו http(s) -> 422.
  // בלי קישור השרת נותן למשרה מזהה manual://
  addManualJob: async (text, title, originalUrl = null) => {
    const response = await apiClient.post('/jobs/text', {
      text,
      title: title || 'משרה ידנית',
      ...(originalUrl ? { url: originalUrl } : {}),
    });
    return response.data;
  },

  // עדכון פרטי משרה באופן ידני
  updateManualJob: async (data) => {
    const response = await apiClient.post('/jobs/manual-update', data);
    return response.data;
  },

  // הזרקת תוכן ידני למשרה קיימת (למשל אחרי כישלון סריקה)
  updateJobContent: async (jobId, content) => {
    const response = await apiClient.post(`/jobs/${jobId}/manual-content`, { content });
    return response.data;
  },

  // מחיקה לפי url הנוכחי של המשרה או לפי הקישור המקורי שנשלח (source_url) -> { deleted }. אין משרה -> 404
  deleteJob: async (url) => {
    const response = await apiClient.delete('/jobs', { params: { url } });
    return response.data;
  },

  // סריקה מחדש
  retryJob: async (url) => {
    const response = await apiClient.post('/jobs/retry', null, { params: { url } });
    return response.data;
  },

  // עדכון פעולה (User Action) - לוגיקה ישנה
  updateJobAction: async (url, action) => {
    const response = await apiClient.post('/jobs/action', { url, action });
    return response.data;
  },

  // עדכון סטטוס מועמדות (לוגיקה חדשה)
  updateApplicationStatus: async (url, status, isArchived = null) => {
    const payload = { url, status };
    if (isArchived !== null) {
      payload.is_archived = isArchived;
    }
    const response = await apiClient.post('/jobs/application-status', payload);
    return response.data;
  },

  // סיכום ההגשות (T58): { total, open, no_response, rejected, reached_phone_screen, reached_interview,
  // last_30_days, median_days_to_response (null = אין נתונים), by_score: [{ band, total, responded_positive,
  // rejected, no_response }], by_source: אותו מבנה עם source במקום band }
  getApplicationStats: async () => {
    const response = await apiClient.get('/applications/stats');
    return response.data;
  },

  // ניקוי הארכיון. הגשות (הוגש, שיחה, ראיון, דחייה, ללא מענה) נשארות. מחזיר { deleted }
  clearHistory: async () => {
    const response = await apiClient.delete('/history');
    return response.data;
  },


  // --- משרות נבחרות (T61). החוזה המלא ודוגמאות JSON: docs/handoff/T61.md ---
  // שגיאות: detail הוא משפט בעברית להצגה. ב-429 הוא { message, retry_at }. אימות של שדה (422) מחזיר רשימה.

  // { settings, roles: [{ title, tier, chance, why, gap, evidence, search_terms, selected }], roles_suggested_at,
  //   companies, max_companies, last_run, next_run_at, running, blocked_by, selected_today }
  getDiscovery: async () => {
    const response = await apiClient.get('/discovery');
    return response.data;
  },

  // רק השדות שנשלחו משתנים. roles = כותרות מתוך roles של getDiscovery. מחזיר את settings המעודכן
  saveDiscoverySettings: async (changes) => {
    const response = await apiClient.put('/discovery/settings', changes);
    return response.data;
  },

  // קישור ללוח של חברה או לאחת המשרות שלה. נבדק מול הלוח (כמה שניות) -> החברה, או 422 / 409 / 502
  addDiscoveryCompany: async (url, name = null) => {
    const response = await apiClient.post('/discovery/companies', { url, ...(name ? { name } : {}) });
    return response.data;
  },

  setDiscoveryCompanyActive: async (companyId, active) => {
    const response = await apiClient.patch(`/discovery/companies/${companyId}`, { active });
    return response.data;
  },

  deleteDiscoveryCompany: async (companyId) => {
    const response = await apiClient.delete(`/discovery/companies/${companyId}`);
    return response.data;
  },

  // { from_jobs: [{ name, platform, url, jobs_count, best_score, applied }], starter: [{ name, platform, url, note }] }
  getDiscoverySuggestions: async () => {
    const response = await apiClient.get('/discovery/suggestions');
    return response.data;
  },

  // כיווני תפקיד מקורות החיים. קריאה ל-Gemini (עד כמה דקות): רק בלחיצת משתמש -> { roles, roles_suggested_at }
  suggestDiscoveryRoles: async () => {
    const response = await apiClient.post('/discovery/roles');
    return response.data;
  },

  // הרצה עכשיו, ברקע (202). ההתקדמות: getDiscovery().running ו-last_run. חסר משהו -> 422, כבר רץ -> 409, מוקדם -> 429
  runDiscovery: async () => {
    const response = await apiClient.post('/discovery/run');
    return response.data;
  },

  // המשרות שנבחרו, החדשות קודם. includeSkipped: גם מה שדורג ולא נבחר, עם skip_reason. job = null: המשרה נמחקה
  getDiscoveryPicks: async ({ days = 30, includeSkipped = false } = {}) => {
    const response = await apiClient.get('/discovery/picks', { params: { days, include_skipped: includeSkipped } });
    return response.data;
  },

  // אישור (או ביטול) לסוכן החיצוני להגיש למשרה הזו -> { id, agent_apply_approved }
  setAgentApproval: async (jobId, approved) => {
    const response = await apiClient.post(`/jobs/${jobId}/agent-approval`, { approved });
    return response.data;
  },


  // --- Agent Tokens (סוכן חיצוני, למשל Manus, שמעדכן סטטוס הגשה דרך /agent/v1) ---
  // משרה שסוכן עדכן מגיעה מ-getJobs עם agent_note (ההערה שלו) ו-agent_updated_at, ומשרה שסוכן שלח עם agent_reason (למה שלח, לא מתאפס).

  // [{ id, name, token_prefix, scopes, created_at, last_used_at, revoked_at }], בלי הטוקן עצמו
  listAgentTokens: async () => {
    const response = await apiClient.get('/agent-tokens');
    return response.data;
  },

  // -> { id, name, token, token_prefix, scopes, created_at }. token מוחזר רק כאן, פעם אחת: להציג ולהעתיק
  createAgentToken: async (name) => {
    const response = await apiClient.post('/agent-tokens', { name });
    return response.data;
  },

  // ביטול (הסוכן מקבל 401 מעכשיו). טוקן שלא קיים -> 404
  revokeAgentToken: async (tokenId) => {
    const response = await apiClient.delete(`/agent-tokens/${tokenId}`);
    return response.data;
  },


  // --- Profile Methods ---

  getResume: async () => {
    const response = await apiClient.get('/profile/resume');
    return response.data;
  },

  getContext: async () => {
    const response = await apiClient.get('/profile/context');
    return response.data;
  },

  saveResume: async (content) => {
    const response = await apiClient.post('/profile/resume', { content });
    return response.data;
  },

  saveContext: async (content) => {
    const response = await apiClient.post('/profile/context', { content });
    return response.data;
  }
};
