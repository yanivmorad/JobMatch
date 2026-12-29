# JobMatch

Paste job posts the way you get them - whole WhatsApp / Telegram messages full of links - and
JobMatch finds the job links, scrapes each posting, scores it against your resume with Google
Gemini (free tier) and keeps everything in Postgres. A React dashboard shows the scores and
tracks your applications.

```
raw message text
   │  POST /api/jobs/raw   (link extraction: drops app-store / group / non-job links, utm, duplicates)
   ▼
PENDING_RESOLVE ──resolver──▶ WAITING_FOR_SCRAPE ──scraper──▶ WAITING_FOR_AI ──AI──▶ COMPLETED
   (HireMeTech → company site)   (ATS API / HTML / Jina / Playwright)   (Gemini, model chain)   score + analysis in the DB
```

The three workers run inside the API process and use the `jobs` table as a queue
(`FOR UPDATE SKIP LOCKED`). Failures end in `FAILED_RESOLVE` / `FAILED_SCRAPE` /
`FAILED_ANALYSIS` / `NO_DATA` (closed job, login wall...) / `DUPLICATE`, each with a message in
`error_log` that the dashboard shows.

## Running locally

### With Docker (everything, on an empty database)

```bash
cp .env.example .env          # fill in GEMINI_API_KEY, JINA_API_KEY (HIRE_ME_TECH_TOKEN optional)
docker compose up --build
```

Open http://127.0.0.1:8000 - the server serves the dashboard too. Postgres runs in the `db`
container (exposed on `127.0.0.1:5434`); the schema is created on start-up. Both ports are
published on `127.0.0.1` only, so other devices on your network can't reach the API (open without
`API_TOKEN`) or the database. To use it from another device, change the `app` port in
`docker-compose.yml` to `"8000:8000"` and set `API_TOKEN`. Your resume and
personal context are read once from `data/resume.txt` and `data/Personal Context.txt` (or the
`RESUME_TEXT` / `PERSONAL_CONTEXT_TEXT` env vars) and then live in the database - edit them in
the Profile tab.

### Without Docker

Python 3.12 (the same as the Dockerfile and CI; `.python-version` says so too), Node 22, a
Postgres 12+. The local `.venv` used to be Python 3.10; if yours still is, recreate it with 3.12
(on Windows: `winget install -e --id Python.Python.3.12 --scope user`, then
`py -3.12 -m venv --clear .venv`). Without `--clear` the old 3.10 packages stay in the folder and
the venv is broken; alternatively rename or delete the old `.venv` first (e.g. `ren .venv .venv310`).
Then reinstall `requirements-dev.txt` as below. On Windows, Playwright's Chromium lives outside the
venv (`%LOCALAPPDATA%\ms-playwright`), so a new venv with the same `playwright` version reuses it.

```bash
py -3.12 -m venv .venv && .venv/Scripts/activate    # Linux/macOS: python3.12 -m venv .venv && source .venv/bin/activate
python --version                                     # Python 3.12.x
pip install -r requirements-dev.txt
playwright install chromium                          # browser for the scraper fallback / HireMeTech
run_server.bat                                       # or: python -m uvicorn src.server:app --reload
cd dashboard && npm ci && npm run dev                # http://localhost:5173 (talks to :8000)
```

Dashboard work without a real server, DB or keys: `python scripts/mock_api.py` (port 8765, in-memory
fake data covering every job status), then `VITE_API_URL=http://127.0.0.1:8765 npm run dev -- --port 5180`
(or the `mock-api` + `dashboard-mock` entries in `.claude/launch.json`). See `dashboard/README.md`.

### Tests

```bash
docker compose up -d db
docker compose exec db createdb -U jobmatch jobmatch_test      # once
# .env: TEST_DATABASE_URL=postgresql://jobmatch:jobmatch@127.0.0.1:5434/jobmatch_test
pytest
```

DB tests are skipped without `TEST_DATABASE_URL` (its database name must contain `test`: the
tests drop the schema). Use `127.0.0.1`, not `localhost`, on Windows.

### CI

GitHub Actions (`.github/workflows/ci.yml`) runs on every push to `main` and every pull request:

- **pytest** on Python 3.12 against a throwaway `postgres:16-alpine` service (`jobmatch_test`),
  with Node 22 for the `tests/js/` checks. The job fails if any DB test is skipped with
  `TEST_DATABASE_URL not set`. No Playwright browser is installed, so `test_playwright_wait.py`
  is skipped there.
- **dashboard**: `npm ci`, `npm run lint -- --max-warnings=0`, `npm run build` (Node 22), and a
  scan of the built `dist/assets/*.js` that fails if the detailed API request/response logging
  (`console.groupCollapsed`, `"Payload:"`, `"Data:"`...) reached the production bundle. It uses the
  same patterns as `tests/test_dashboard_prod_logging.py`, which the pytest job skips (no `npm ci` there).

No secrets: the workflow has no Gemini / Jina / HireMeTech keys and makes no calls to them.

### Checking the scraper and the AI on real data

```bash
python scripts/test_scraper.py data/links.txt     # resolve + scrape, no AI; table per site
python scripts/test_analysis.py --runs 2          # AI on scraped jobs, twice each: validity + score spread
```

Reports go to `logs/`.

## Configuration

Every variable the server reads (`src/`); `.env.example` has the same list with comments. Empty =
the default.

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | Postgres connection string (Neon/Supabase). Or `PG_*` locally. |
| `PG_USER`, `PG_PASSWORD`, `PG_DB`, `PG_HOST`, `PG_PORT` | Local Postgres without Docker, used only when `DATABASE_URL` is empty (default host `localhost`, port `5432`). |
| `DB_POOL_MAX` | Most connections in the server's DB pool (default `5`, at least 1). The pool opens one and closes idle ones after a minute, so Neon can sleep. |
| `GEMINI_API_KEY` | Google AI Studio key (free tier). |
| `JINA_API_KEY` | Jina Reader key (scraper). |
| `API_TOKEN` | Shared secret: every `/api/*` call needs `Authorization: Bearer <token>`. Unset = open API (local only). |
| `CORS_ORIGINS` | Browser origins allowed to call the API, comma separated. Default `*` (the auth is the header token, not cookies). |
| `HOST` | Where the local server listens (`run_server.bat`, `python src/server.py`). Default `127.0.0.1` (this computer only); `0.0.0.0` opens it to your network, so set `API_TOKEN` too. Not used by Docker / Render, which always listen on `0.0.0.0`. |
| `DASHBOARD_DIR` | The built dashboard the server serves at `/`. Default `dashboard/dist` (what `npm run build` and the Dockerfile produce). When the folder doesn't exist the server runs without it (API only). |
| `HIRE_ME_TECH_TOKEN` | `auth_token` from hiremetech.com localStorage (sign in, DevTools → Application → Local Storage). Expires after **7 days**. Without a valid one HireMeTech jobs are still scored from HireMeTech's public API (full description, no company name or apply link). With one, the API gives the company's apply link - no browser needed, so it works on Render free too. |
| `GEMINI_MODEL` / `GEMINI_MODELS` | One model, or a chain. Default chain: `gemini-3.5-flash-lite, gemini-2.5-flash-lite, gemini-3-flash-preview`. |
| `GEMINI_RPM` / `GEMINI_RPD` | Local rate limit (default 10/min, no daily cap). |
| `MAX_DESCRIPTION_CHARS` | The job description sent to the AI is cleaned and cut to this many characters (default 8000). |
| `MAX_JOB_ATTEMPTS` | Automatic retries for transient failures (timeouts, 5xx, a crash mid-job) before `FAILED_*` (default 3). |
| `ENABLE_PLAYWRIGHT` | `false` = no browser (saves ~300 MB RAM). |
| `IDLE_POLL_MAX_SECONDS` | Safety-net queue polling when idle (default 3600). |
| `ARCHIVE_RETENTION_DAYS` | The daily maintenance first archives analyzed jobs still in the feed (untouched, no user action) for 7 days (`user_action = 'stale'`, fixed in code), and the count below starts then. Archived jobs are deleted automatically after this many days in the archive (default 90), by the daily maintenance. Never deleted: applications in any stage (`applied`, `phone_screen`, `interview`, `rejected`, `ghosted`), jobs that were applied to and later marked `not_relevant` (`applied_at` is set), and jobs that are not archived. Counted from the last change to the job, so it never deletes earlier. Max 36500 (100 years = keep forever). Invalid, 0 or negative = 90; above the max = 36500; both with a warning. |
| `DEBUG_SCREENSHOTS` | `true` = the resolver saves debug screenshots to `$LOG_DIR/debug` (default off). |
| `LOG_DIR` | Base folder for logs and debug output (default `logs/` in the project). |
| `RESUME_TEXT`, `PERSONAL_CONTEXT_TEXT` (or `*_FILE`) | Seed the profile on first run. |
| `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_APP_SECRET`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_ALLOWED_NUMBERS` | The WhatsApp bot (all five, or the bot is off). See [WhatsApp bot](#whatsapp-bot). `WHATSAPP_GRAPH_VERSION` is optional (default `v27.0`). |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_ALLOWED_CHAT_IDS` | The Telegram bot: the token from @BotFather turns it on; only the listed chat ids get answers (until then the bot answers only `/id`). See [Telegram bot](#telegram-bot). |
| `RENDER_EXTERNAL_URL` | Set by Render itself (the service's full onrender.com URL). The bots link to the dashboard with it, and the Telegram webhook is registered at it on every start. Not set locally. |

The personal context file is part of the prompt and its rules win: hard filters (student
roles, mandatory degree...), scoring tiers and how to judge the chance of an interview.

## API (for the dashboard and future bots)

Every route the server has (`src/routes/*`, `src/server.py`). The common rules:

- **Token.** When `API_TOKEN` is set, every `/api/*` call needs `Authorization: Bearer <token>`
  (or `X-API-Key: <token>`), otherwise 401 `Missing or invalid API token`. `/health`, `/ping`,
  `/webhooks/*` and the dashboard itself need no token.
- **Errors** are `HTTPException`s: `{"detail": ...}` with the status code.
- **422** when the body or query does not validate: a missing field, a wrong type, an unknown
  `action` (`/jobs/action`) or `status` (`/jobs/application-status`), `text` over 200,000
  characters (`/jobs/raw`, `/jobs/extract-links`), a non-numeric `{id}` in `/jobs/{id}/manual-content`.
- **404 `{"detail": "Job not found"}`** from every route that updates or deletes one job by
  `url` / `id` (`DELETE /jobs`, `/jobs/action`, `/jobs/application-status`, `/jobs/manual-update`,
  `/jobs/{id}/manual-content`, `/jobs/retry`), and from `GET /jobs/{id}`.
- **409** for a link that already exists, matched by the job's `url` or `source_url` (the link it
  was sent with): `detail: {message, url, date}`. The dashboard shows it as "scanned before".

| Endpoint | |
|---|---|
| `POST /api/jobs/raw` `{text}` | Extract job links from raw text and queue them. Returns `added_jobs: [{id, url}]`, `skipped_urls` (existing jobs, with `id`) and `ignored` (non-job links with a reason; a link that cannot be parsed, e.g. a port out of range, is ignored as invalid and the rest of the message is still queued). |
| `POST /api/jobs/extract-links` `{text}` | Preview only, nothing saved. |
| `GET /api/jobs/{id}` | One job, complete: `status`, `suitability_score`, `recommendation`, `showstoppers`, `model`..., plus what `/results` leaves out (`full_description`, `formatted_message`, `job_summary_hebrew`, `analysis_result`). Also `events: [{from_status, to_status, score, source, created_at}]`, the history of the application status, oldest first: one entry per real change, `score` = the `suitability_score` at that moment (or null), `source` = `user` / `agent` / `auto` (marked `ghosted` by the maintenance) / `backfill` (applications from before the history existed; estimated times). The dashboard loads it when a job is opened. 404 when there is no such job, 422 for an id outside 1..2^31-1. |
| `GET /api/results` | All jobs, light: without `full_description`, the raw `analysis_result`, `formatted_message`, `job_summary_hebrew` and `events` (get them from `GET /api/jobs/{id}`). |
| `GET /api/jobs/queue` | Counts per status + a version (cheap polling) + whether the AI is paused by the quota. |
| `POST /api/jobs/url` `{urls: [...]}` | Queue a ready list of links (the browser extension). Each link is normalized like in `/jobs/raw`; non-http(s) links and repeats in the list are dropped. Returns `added`, `added_jobs: [{id, url}]`, `added_urls`, `skipped`, `skipped_urls` (existing jobs, with `id`). With a **single** link that already exists: 409. A link that cannot be parsed (port out of range, `http://[`) -> 422 for the whole request. |
| `POST /api/jobs/text` `{text, title?, company?, url?}` | A job pasted as text (skips scraping, straight to the AI). Returns `{message, url, id}`. `url` (optional) is the job's link: normalized like `/jobs/url` and saved as the job's `url`, so the dashboard links to it. An existing link (`url` or `source_url`) -> 409 as in `/jobs/url`; not an http(s) link -> 422. Without it the job gets a `manual://` id. |
| `POST /api/jobs/{id}/manual-content` `{content}` | Text pasted for an existing job (e.g. after a failed scrape) becomes its description, and the job goes straight to the AI (`WAITING_FOR_AI`). Returns `{status: "success", message}`. 404 when there is no such job, 422 for an id outside 1..2^31-1. |
| `POST /api/jobs/manual-update` `{url, company, title, description}` | Edit a job's details and send it to the AI again. The job becomes `source=manual` (a later retry re-analyzes this text instead of scraping) and leaves the archive. 404 when there is no such job. |
| `POST /api/jobs/retry?url=` | Retry from the failed stage. Returns `{message, status}` (the status it went back to). 404 when there is no such job. |
| `POST /api/jobs/action` `{url, action}` | The user's decision. `action`: `applied` (application status `applied`, archived), `ignored` (`not_relevant`, archived), `archive` (archived, status `pending`; an application - `applied`, `phone_screen`, `interview`, `rejected`, `ghosted` - is only archived and keeps its status, `applied_at` and history), `none` (back to the board: `pending`, not archived). Anything else -> 422. 404 when there is no such job. |
| `POST /api/jobs/application-status` `{url, status, is_archived?}` | The application status: `pending`, `not_relevant`, `applied`, `phone_screen`, `interview`, `rejected`, `ghosted` (anything else -> 422). Without `is_archived`, `not_relevant` / `rejected` / `ghosted` are archived and the rest are not. 404 when there is no such job. |
| `DELETE /api/jobs?url=` | Delete by the job's current `url` or by the link it was sent with (`source_url`, e.g. a HireMeTech / short link already resolved), the same match as the duplicate check. Returns `deleted` (normally 1; every job matching the link). 404 when nothing matches. |
| `DELETE /api/history` | Clear the archive: delete the archived jobs, except applications (`applied`, `phone_screen`, `interview`, `rejected`, `ghosted`, or any job with `applied_at`, e.g. later marked `not_relevant`), which are kept. Returns `{message, deleted}`; nothing to delete is not an error (200, `deleted: 0`). To delete one application: `DELETE /api/jobs?url=`. |
| `GET /api/discovery` | Selected jobs (see "Selected jobs" below): `settings` (`enabled, include, exclude, locations, allow_remote, daily_limit, roles`), `roles` (the suggested role directions, `selected` = used in the search), `roles_suggested_at`, `companies` (`id, name, platform, active, open_count, matched_count, last_ok_at, last_error`), `max_companies`, `last_run` (`started_at, finished_at, scanned, new, matched, selected, error, note`, or `null`), `next_run_at`, `running`, `blocked_by` (`disabled` / `no_terms` / `no_companies` / `null`: why nothing will run) and `selected_today`. The board reference and Comeet's token are never returned. |
| `PUT /api/discovery/settings` | Change the settings; a field that is not sent stays as it is, `null` -> 422. `include` / `exclude` up to 30 phrases, `locations` up to 20, 60 characters each, `daily_limit` 1-10 (default 5), `roles` = titles from the suggestions (another title -> 422). Returns the settings. |
| `POST /api/discovery/companies` `{url, name?}` | Follow a company, from a link to its job board or to one of its jobs (Greenhouse, Lever, Ashby, SmartRecruiters, Comeet, Workday). The board is read once to check it. 422 for an unsupported link, a board that does not exist, or over 60 companies; 409 when it is already followed; 502 when the board did not answer. |
| `PATCH /api/discovery/companies/{id}` `{active}`, `DELETE /api/discovery/companies/{id}` | Pause / resume, or stop following (jobs that are already in the pipeline stay). 404 when there is no such company. |
| `GET /api/discovery/suggestions` | Companies to follow, without the ones already followed: `from_jobs` (from the links of the existing jobs, with `jobs_count`, `best_score`, `applied`) and `starter` (`services/starter_boards.py`). No outgoing requests. |
| `POST /api/discovery/roles` | Role directions that fit the resume: 1-2 Gemini requests, only when the user asks. A direction that was already chosen is kept. Returns `{roles, roles_suggested_at}`. 422 without a resume, 409 while a previous request runs, 429 when no model is available (`detail: {message, retry_at}` and `Retry-After`), 502 when the answer is unusable. |
| `POST /api/discovery/run` | Run now, in the background -> 202. 422 when something is missing (`blocked_by`), 409 when it already runs, 429 less than 10 minutes after the previous run started. |
| `GET /api/discovery/picks?days=30&include_skipped=false` | The jobs that were selected in the last `days` (1-90), newest first: the posting, `chance`, `interest`, `career_step` and `reason` from the quick ranking, `agent_apply_approved`, and `job` (its state in the pipeline: `id, url, status, application_status, is_archived, suitability_score, provisional, recommendation, career_step, career_step_reason, salary_quote, conditions`; `null` when it was deleted). `include_skipped=true` adds what was ranked and not selected, with `skip_reason` (`blocker`, `low_chance`, `low_interest`, `duplicate`, and `over_limit` / `unranked`, which compete again in the next run). |
| `POST /api/jobs/{id}/agent-approval` `{approved}` | The user's approval (or its cancellation) for the external agent to apply to a job that JobMatch found. Returns `{id, agent_apply_approved}`. 404 when there is no such job. Agents cannot call it. |
| `GET /api/applications/stats` | Summary of the applications: jobs whose status is now `applied`, `phone_screen`, `interview`, `rejected` or `ghosted` (an undone "applied" is not counted). `total` = `open` + `no_response` (`ghosted`) + `rejected`; `reached_phone_screen`, `reached_interview` (ever in this application, also if rejected later or if the status was corrected back to `applied`; only going back to `pending` starts over; each stage on its own, so an interview without a phone screen counts only as an interview); `last_30_days` (by `applied_at`); `median_days_to_response` (from applying to the first phone screen / interview / rejection, one decimal, null when unknown; `backfill` applications are left out because their times are estimated); `by_score: [{band, total, responded_positive, rejected, no_response}]` by the score when applying, always four bands (`80+`, `60-79`, `<60`, `unknown`); `by_source`: the same with the job's `source`, largest first. `responded_positive` = reached a phone screen or an interview. |
| `GET /api/results` (agent fields) | Every job also carries `agent_note` (the note from the last external-agent update, e.g. `2026-12-01: rejection email`) and `agent_updated_at`; both `null` when no agent touched the job. Also `agent_reason`: why an agent sent the job (`POST /agent/v1/jobs`), `null` otherwise. |
| `POST /api/agent-tokens` `{name}` | Create a restricted token for an external agent (e.g. Manus). Returns `{id, name, token, token_prefix, scopes, created_at}`; `token` (`jmag_...`) is shown **only here, once**: only its SHA-256 is stored. Empty name -> 422. |
| `GET /api/agent-tokens` | The agent tokens without the token or its hash: `id, name, token_prefix, scopes, created_at, last_used_at, revoked_at`. |
| `DELETE /api/agent-tokens/{id}` | Revoke (soft: `revoked_at`); the agent gets 401 from then on. 404 when there is no such token. |
| `GET /agent/v1/applications?status=` | **Agent token only** (Bearer / `X-API-Key`; required even without `API_TOKEN`, the main token is rejected -> 401). The jobs the user applied to (`applied`, `phone_screen`, `interview`, `rejected`, `ghosted`, archived included), newest first: `id, title, company, url, applied_at, application_status, agent_note, agent_updated_at, agent_reason`. No description, analysis or profile. `status` filters (other values -> 422). |
| `GET /agent/v1/application-statuses` | Agent token only. The values an agent may send, `[{value, label, description}]` (Hebrew label, English description). |
| `POST /agent/v1/applications/{id}/status` `{status, note?, evidence_date?}` | Agent token only. Update an application from an email: `status` one of the values above (anything else, including `pending` / `not_relevant` -> 422), `note` up to 500 chars, `evidence_date` `YYYY-MM-DD` (saved at the start of the note). Same side effects as `/api/jobs/application-status` (`rejected` / `ghosted` are archived), plus `agent_note` (kept when neither `note` nor `evidence_date` is sent) and `agent_updated_at`. A manual status change from the dashboard (`/jobs/application-status`, `/jobs/action`) clears both (`agent_reason` is kept). Returns the updated application. 404 when the job doesn't exist or wasn't applied to. |
| `POST /agent/v1/jobs` `{text, found_by?, note?}` | Agent token with scope `jobs:write` (new tokens get it; tokens created before it -> 403). The agent sends job links: one link, several, or a whole message (`text` up to 20,000 chars). Same intake as `/api/jobs/raw` (extraction, filtering, duplicates, wake-up) with `source='agent'`. `found_by` `user` (default, the user sent the link) or `agent` (found by the agent); `note` up to 500 chars. The note, prefixed with `נמצאה ע״י הסוכן` when `found_by=agent`, is saved as `agent_reason` on **added** jobs only. Unlike `agent_note`, no manual action clears it. Limits (constants in `agent_routes.py`): over 20 job links -> 422, over 50 new agent jobs per rolling 24 hours (`created_at`, duplicates don't count) -> 429; in both cases nothing is added. Returns `{added: [{id, url}], existing: [{id, url}], ignored: [{url, reason}], remaining_today}`. |
| `GET /agent/v1/jobs?ids=&sent_by_agent=&since=&min_score=&not_applied=&ready_to_apply=&origin=&limit=` | Agent token with scope `jobs:write` (the same scope covers reading jobs, so tokens from `POST /agent/v1/jobs` work as is; older tokens -> 403). What happened with jobs, newest first (`created_at`): `id, title, company, url, status` (a `JOB_STATUSES` value), `score_status` (`final`: `COMPLETED` with a score; `provisional`: `COMPLETED` with a score from a backup model; `failed`: `FAILED_*`, `NO_DATA`, or `COMPLETED` without a valid score; `duplicate`; `in_progress`: any other status), `score` (`suitability_score`), `recommendation` and `summary` (`job_summary_hebrew`) from the analysis, each cut to 300 chars, `acceptance_probability` (0-100 or `null`), `blockers` (`showstoppers` + `hard_filter_hits`, no duplicates, up to 5 of 200 chars), `provisional` (`null` before the analysis, `false` for old ones), `ready_to_apply` (`true` only when the analysis says boolean `true`, is not provisional, has no `hard_filter_hits` and recommends `להגיש`, `score_status` is `final`, it is not applied, not relevant or archived, it was analyzed after the last save of the resume and the context, and a job that JobMatch found was approved by the user; missing or malformed -> `false`), `applied, application_status, user_action, sent_by_agent` (`source='agent'`), `origin` (`discovery`: JobMatch found it, `agent`: an agent sent it, `user`: the rest), `approved_by_user` (`agent_apply_approved` for `discovery`, else `null`), `agent_reason, created_at, analyzed_at`. `score`, `recommendation`, `summary`, `acceptance_probability` and `blockers` are returned only when `score_status` is `final`, else `null` / `[]` (and `ready_to_apply` `false`): a temporary score is never sent, and neither is an older analysis that is still stored (re-analysis, or a failure after it). `provisional` and `analyzed_at` are `null` unless `COMPLETED`. `/api/*` still shows everything. Fixed column list in `list_agent_jobs`: no description, full analysis, gaps, resume, profile, `manual_text`, `error_log` or `agent_note`. Filters combine: `ids` comma-separated, up to 50 (invalid -> 422), `sent_by_agent` true/false, `since` ISO date or date-time, `min_score` 0-100 (only `score_status` `final`), `not_applied=true` (not applied and not marked not relevant), `ready_to_apply=true` (only jobs ready to apply to), `origin`, `limit` default 50, max 200. |
| `GET /agent/v1/queue?ids=` | Agent token with scope `jobs:write`. Is the analysis done, and when to check again. `ids` as in `GET /agent/v1/jobs` (up to 50, invalid -> 422); without it, the whole queue. Returns `all_done` (none of the jobs is in progress; provisional, failed and duplicate count as done), `in_progress, final, provisional, failed, duplicate` (counts by `score_status`; without `ids` only `in_progress`, the rest `null`), `in_progress_ids` (oldest first, max 50), `missing_ids` (do not exist), `jobs_ahead` (other jobs in progress that are ahead of the last requested one, in the queue order; 0 without `ids`), `ai_paused_until` (when the queue continues, if it waits for a Gemini model, else `null`), `next_check_in_seconds` and `next_check_at` (`null` when done). The wait is a rough 60 s per job, 120-600 s, so that the regular checks keep the free Render service awake; only when the AI is paused for more than an hour and every requested job already waits for it, the next check is shortly after the pause ends (`next_check_seconds` in `agent_routes.py`). No scores and no internal error text. |
| `POST /agent/v1/jobs/{id}/applied` `{note?}` | Agent token with scope `applications:write` (every existing token has it). Mark a job as applied, after the application was really submitted (the user said so, or the agent submitted it with the user's permission and saw a confirmation). The body is optional; `note` up to 500 chars (over -> 422). A job without a decision (`pending`) becomes `applied` with the same side effects as `/api/jobs/application-status`, plus `agent_note` (when sent) and `agent_updated_at`; `agent_reason` is kept. A job that is already an application (any of the five statuses) -> 200 and nothing changes. A job marked not relevant (`not_relevant` / `user_action='ignored'`) -> 409 and nothing changes. The condition is part of the `UPDATE`, so a concurrent decision by the user is never overwritten. Returns the application (same fields as `GET /agent/v1/applications`). 404 when the job doesn't exist. |
| `POST /agent/v1/jobs/{id}/status` `{status, note?, evidence_date?}` | Agent token with scope `applications:write` (every existing token has it). Move **any** job from any status to any status: `pending`, `not_relevant`, `applied`, `phone_screen`, `interview`, `rejected`, `ghosted` (else 422), also over a decision the user made. Same side effects as `/api/jobs/application-status` (`user_action`, archive, `applied_at`; `pending` returns the job to the feed and clears `applied_at`). `note` / `evidence_date` as above, but a status change without a note clears the previous `agent_note`. Same status -> 200 and nothing changes, except a new note if sent (`pending` still returns a stale / archived job to the feed). Returns the fields of `GET /agent/v1/jobs` plus `previous_status` (read under a row lock, so it is right under a concurrent change), `applied_at`, `agent_note, agent_updated_at`. 404 when the job doesn't exist. When the agent may use each status is written in `src/agent_instructions.md`. |
| `GET /agent/v1/instructions` | **Open, no token** (no data or secrets). Markdown instructions for the agent (`text/markdown`), from `src/agent_instructions.md`: auth, every endpoint with full URL and examples, workflow, matching rules, errors, boundaries, report format. Full URLs are built from the request (`X-Forwarded-Proto` / `X-Forwarded-Host` behind Render's proxy, else `Host`; invalid values fall back to the request URL). |
| `GET /agent/v1/openapi.json` | **Open, no token.** OpenAPI of the protected `/agent/v1` endpoints only (no `/api`, no `/webhooks`), `servers` = the same dynamic base URL, auth as `securitySchemes` (Bearer / `X-API-Key`). The main `/openapi.json` and `/docs` stay off when `API_TOKEN` is set. |
| `GET/POST /api/profile/resume`, `/api/profile/context` | The profile (stored in the DB). `GET` returns `{content, updated_at}`, `POST {content}` returns `{message, updated_at}`. `updated_at` is ISO 8601 (UTC), set on every save, `null` when nothing was saved yet. |
| `GET /health` | No token: `status`, `uptime_seconds`, `db.ok` (+ `latency_ms`) and `running` per worker. No error text. 503 when degraded. |
| `GET /api/health` | The full detail (token required): DB error, per-worker counters and last error, AI quota state per model, HireMeTech token expiry. Same 200/503 as `/health`. |
| `GET /ping` | Liveness without touching the DB (for health checks / keep-alive). |
| `GET /webhooks/whatsapp` | Meta's one-time webhook verification (echoes `hub.challenge`; a wrong verify token -> 403). 404 while the bot is not configured. |
| `POST /webhooks/whatsapp` | Incoming WhatsApp messages. No `API_TOKEN`: checked by the `X-Hub-Signature-256` signature (App Secret) -> 401 when it doesn't match. Answers `{ok: true}` at once and works in the background. 413 over 4 MB, 400 for invalid JSON, 404 while the bot is not configured. |
| `POST /webhooks/telegram` | Incoming Telegram updates. No `API_TOKEN`: checked by the `X-Telegram-Bot-Api-Secret-Token` header (derived from the bot token) -> 401 when it doesn't match. Answers `{ok: true}` at once and works in the background. 413 over 4 MB, 400 for invalid JSON, 404 while the bot is not configured. |
| `GET /` (and any other path) | The built dashboard (`dashboard/dist`, or `DASHBOARD_DIR`), when that folder exists. Registered last, so it never hides a route above. |
| `GET /docs`, `/docs/oauth2-redirect`, `/redoc`, `/openapi.json` | FastAPI's generated API docs. Only served when `API_TOKEN` is not set (local dev); with `API_TOKEN` (cloud) they answer 404, since they describe the routes. Decided at startup, so changing the token needs a restart. |

A bot only needs `POST /api/jobs/raw` with the message text and then `GET /api/jobs/{id}` until
the status is `COMPLETED` (or a failure status). The WhatsApp bot does this inside the server: it
queues the message's links and sends the score back when each job finishes.

### Selected jobs (discovery)

JobMatch can also look for jobs by itself: `discovery_worker` reads the public job boards of the companies you
follow, about once a day, and sends a few selected jobs through the normal pipeline (`source='discovery'`). It is
**off** until you turn it on, and does nothing without a search phrase (or a chosen role) and an active company.

1. **Scan.** One company at a time. Titles and locations are filtered in code, and only matching postings are stored.
   A company that fails is recorded (`last_error`) and does not stop the others.
2. **Rank.** Up to 40 new postings, spread between the companies, go to Gemini together in one request (two if the
   first answer is unusable), at most once per day (Israel time). Postings the user already has are skipped before that. If no model is
   available, the postings wait for the next run.
3. **Select.** Up to `daily_limit` per day enter the pipeline, behind the user's own jobs in every queue. With a description
   from the board they go straight to the analysis; without one they are scraped like any link.

A run starts when 20 hours passed since the previous one (and 10 minutes after the last change in the settings or a new
company, so that several changes enter one run), or on `POST /api/discovery/run`. On a server that sleeps it
starts at the next wake-up. Progress is saved after every company, so a run that was cut off continues from the next company
(right away after a clean shutdown, after 30 minutes if the server was killed). The worker sleeps until the next run and does not poll.

The external agent never applies to these jobs on its own: `ready_to_apply` stays `false` until the user approves the job.

## Limits of the free services (checked 2026-11-22)

**Gemini.** Google does not publish the per-model free-tier numbers in its docs - they are shown
in AI Studio (https://aistudio.google.com/rate-limit) and are per project, per model; daily
quotas reset at midnight Pacific. Measured from Gemini's own 429:
`GenerateRequestsPerDayPerProjectPerModel-FreeTier = 20` for `gemini-2.5-flash-lite`.
`gemini-3.5-flash-lite` handled 40+ requests the same day without a 429. Free-tier prompts may
be used by Google to improve its products. What JobMatch does about it:
- one primary model (the first in the chain), because different models score differently (the same
  job got 60-88 across four models). On 429 / 503 / a used-up quota the job goes back to the queue,
  without counting as a failed attempt, and waits for the primary model for up to an hour of
  continuous unavailability. Only then does the next model in the chain take over, and its result
  is saved with `provisional: true`. If the primary model no longer exists (404) the next one takes over at
  once, but its results are still `provisional`: no job is marked `ready_to_apply` until you put an
  existing model first in the chain (`GEMINI_MODELS`). The log shows a warning for each such job;
- a score of 70 or more is analyzed a second time and the lower result is kept (`second_check`),
  so a strong job costs two requests;
- selected jobs (discovery) add at most 12 requests a day with the default `daily_limit` of 5: one or two to rank, and
  one or two for each selected job;
- while the queue waits, the dashboard shows a banner with the resume time;
- the job description is cleaned and cut to `MAX_DESCRIPTION_CHARS` (8000) - about half the
  tokens on real postings;
- `GEMINI_RPM` (10) spaces the requests.

**Jina Reader** (jina.ai/reader): a new key gets 10M free tokens. The same page lists 500 RPM for
a free key in its table and 100 RPM in its FAQ. JobMatch sends a few requests per job.

**Render (free web service).** 0.1 CPU / 512 MB, an ephemeral disk, 750 free instance hours per
workspace per month, and it **spins down after 15 minutes without inbound HTTP traffic**
(about a minute to wake up). While it sleeps the workers don't run - queued jobs wait until the
next request wakes it. Render's docs also say it may suspend a free service that generates an
unusually high volume of outbound traffic (JobMatch makes a handful of requests per job).

**Company job boards** (checked 2026-12-29, by calling them). The public boards of Greenhouse, Lever, Ashby,
SmartRecruiters, Comeet and Workday answer without a key or an account. No published rate limit was looked up, so JobMatch reads each
company about once a day, one request at a time, and up to 60 companies. A board can be big (6 MB for a Lever board with 315 jobs):
an answer over 12 MB is rejected, and Workday and SmartRecruiters are read up to 400 and 1,000 jobs. Ashby and
SmartRecruiters return an empty list also for a company that does not exist.

**Neon (free).** 1 GB storage per project, 100 CU-hours per project per month (400 h at the
smallest 0.25 CU), the compute scales to zero after 5 min without queries (suspended time is
free), 5 GB egress, and no deletion for inactivity. JobMatch is built to let it sleep: workers
are woken by new jobs instead of polling, idle polling is hourly, and `/ping` doesn't query.

**Telegram Bot API** (checked 2026-11-26, core.telegram.org/bots). Free: bots message their users
at no cost (paid broadcasts start above ~30 messages/second). Webhook only over HTTPS on ports 443,
80, 88 or 8443; a webhook and `getUpdates` can't be used together. A request that doesn't get a
2XX is retried "a reasonable number of attempts", and undelivered updates are kept up to 24 hours,
so a message sent while Render sleeps still arrives; `update_id` dedupes repeats. Sending: avoid
more than one message per second in a single chat; `text` is up to 4096 characters (the
`sendMessage` reference, read from a summary of the page).

**WhatsApp Cloud API** (checked 2026-11-26; pricing: https://developers.facebook.com/docs/whatsapp/pricing). Messages from the
user to the bot are free. Replies inside the 24-hour customer service window (opened by the user's
message) are *service* messages: 1,000 free per business phone number per month, then charged
(since 2026-10-01; the rate card is a separate file - a payment method must be on file or
service messages stop after the free tier). Free-form text is allowed only inside that window,
so the bot answers only people who wrote to it, and the score usually arrives within minutes.
Text body: max 4096 characters. Throughput: 1 message per 6 seconds to the same user (bursts
allowed). A webhook that is not answered with 200 is retried for up to 7 days and may arrive
more than once - the bot deduplicates by message id. Some webhooks are not sent while the Meta
app is in Dev mode. The temporary access token from the dashboard expires within hours; use a
System User token.

**Supabase (free)** would also work (500 MB database), but free projects are **paused after one
week of inactivity**. **Render's free Postgres** is deleted 30 days after creation.

## Deploying (Render + Neon)

1. Create a Neon project and copy its connection string (the direct one, or the `-pooler` one -
   both work).
2. Render: New → Blueprint → this repository. `render.yaml` creates one Docker web service.
   Fill in `DATABASE_URL`, `GEMINI_API_KEY`, `JINA_API_KEY`, `RESUME_TEXT`,
   `PERSONAL_CONTEXT_TEXT` (and `HIRE_ME_TECH_TOKEN` if you have one). Render generates
   `API_TOKEN`; copy it from the service's Environment page - the dashboard asks for it once.
   A Docker service on the free instance type worked (deployed 2026-11-25).
3. Open `https://<service>.onrender.com`. `/health` should report `"status": "ok"`.

Instead of `RESUME_TEXT`, you can add Render *secret files* named `resume.txt` and
`personal_context.txt` (mounted at `/etc/secrets/`).

### Keeping it awake (optional)

On the free plan the service sleeps after 15 minutes without requests. To keep the workers
running, ping `https://<service>.onrender.com/ping` every 10-14 minutes from an external
scheduler:
- **cron-job.org** - free (donation-funded), down to once a minute;
- **UptimeRobot** - free plan: 50 monitors, 5-minute interval, commercial use allowed.

Cost: $0. Trade-offs: one always-on service uses ~744 of the 750 free Render hours per month,
so there is nothing left for other free services in the same workspace; and Neon is unaffected
because `/ping` doesn't touch the database. Without the ping, things still work - jobs just
wait until the next visit or message wakes the service (~1 minute). The alternative is Render's
paid `starter` instance (0.5 CPU / 512 MB, no spin-down) - its price was not on the Render docs
pages checked; see the pricing page.

## WhatsApp bot

Forward a job message to the bot's WhatsApp number; it answers with how many jobs it queued, then
sends the score of each job when the analysis finishes (or why it failed). Only the numbers in
`WHATSAPP_ALLOWED_NUMBERS` get an answer. Step-by-step setup in Meta and Render (Hebrew):
[docs/whatsapp-setup.md](docs/whatsapp-setup.md). Without the five `WHATSAPP_*` variables the
webhook answers 404 and nothing else changes.

On the free Render plan a message that arrives while the service sleeps wakes it; Meta retries
until it gets a 200, so nothing is lost, but the first answer can take a minute or more.

## Telegram bot

The same as the WhatsApp bot, with a simpler setup: create a bot with @BotFather, put its token in
`TELEGRAM_BOT_TOKEN` on Render and deploy. On every start the server registers its webhook at
`RENDER_EXTERNAL_URL`/webhooks/telegram with a secret derived from the token. Send the bot `/id`,
put the number it answers in `TELEGRAM_ALLOWED_CHAT_IDS` and deploy again. Step by step (Hebrew):
[docs/telegram-setup.md](docs/telegram-setup.md).

## Manus connection

Manus (an AI agent connected to your Gmail) can read your submitted applications through the token-limited
`/agent/v1` API and update their status from company replies. It can also send jobs to JobMatch
(`POST /agent/v1/jobs`): links you send it, and jobs it finds by criteria you give it (max 50 a day), and tell you
what happened with them: status, score and a short recommendation (`GET /agent/v1/jobs`). The analysis takes time, so
the agent asks `GET /agent/v1/queue` whether it is done and when to check again, and brings you one report with final
scores only (a temporary score from a backup model is not sent to the agent, only the fact that there is one). After an application was
submitted, it can mark the job as applied (`POST /agent/v1/jobs/{id}/applied`), and it can move any job to any status,
for example "not relevant" when you ask for it, or back (`POST /agent/v1/jobs/{id}/status`). JobMatch itself never
submits applications; the instructions tell the agent to only prepare them, unless you explicitly told it to submit.
Any other agent (e.g. Muse) connects the same way. Manus gets one link,
`https://<service>/agent/v1/instructions`, plus the agent token. Setup (Hebrew, 3 steps):
[docs/manus-setup.md](docs/manus-setup.md).

## Project layout

```
src/
  server.py               FastAPI app: /api, /webhooks, /health, /ping, serves dashboard/dist
  workers/                resolver / scraper / AI / discovery / maintenance loops, rate limiter, wake-ups
  engine.py               Gemini call, prompt, response schema (Pydantic)
  scraper_service/        resolvers (HireMeTech), Jina + Playwright scraper, ATS APIs, validation
  services/               link extraction, intake, description condensing, profile, auth, discovery (job boards, ranking)
  db/                     schema (idempotent migrations) and queries
  routes/                 API routes
dashboard/                React + Vite + Tailwind
scripts/                  test_scraper.py, test_analysis.py
tests/                    pytest (DB tests need TEST_DATABASE_URL)
```
