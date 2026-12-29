"""
צינור העיבוד: 3 workers שמשתמשים ב-Postgres כתור (FOR UPDATE SKIP LOCKED) + תחזוקה יומית.

    PENDING_RESOLVE -> (resolver) -> WAITING_FOR_SCRAPE -> (scraper) -> WAITING_FOR_AI -> (ai) -> COMPLETED

כל צעד הוא פונקציה שמטפלת במשרה אחת (resolve_next / scrape_next / analyze_next) ומחזירה
האם הייתה עבודה. _run_loop מריץ אותה בלולאה:
- תור ריק -> IdleWaiter (מתעורר מיד ב-notify, אחרת בדיקה כל 1, 2, 4... עד IDLE_POLL_MAX_SECONDS,
  ברירת מחדל 3600 שניות. ההסבר למה כל כך נדיר: queue_signal.py)
- שגיאה של הלולאה עצמה (למשל ה-DB לא זמין רגעית) -> רישום והמתנה, וה-worker ממשיך לחיות.
  (קודם חריגה כזו הרגה את ה-worker בשקט, והצינור נעצר עד הפעלה מחדש)

ניסיונות חוזרים: תקלה זמנית (timeout / 5xx / רשת) -> fail_or_retry: חוזרת לתור עם backoff
עד MAX_JOB_ATTEMPTS (ברירת מחדל 3), ואז FAILED_*. 429 / 503 של Gemini -> המשרה חוזרת לתור בלי
להיספר כניסיון, וה-AI worker מחכה למודל הראשי עד שעה לפני שהוא תופס משרה. אחרי שעה (או מיד ב-404): מודל גיבוי,
והתוצאה מסומנת provisional (ModelPool ב-rate_limiter).
ציון של 70 ומעלה מהמודל הראשי מקבל ניתוח שני, והנמוך מהשניים נשמר (analyze_next). מודל לא זמין
בבדיקה השנייה -> המשרה מחכה בתור, והניתוח הראשון נשמר בזיכרון ולא נשלח שוב.

timeout של צעד (*_TIMEOUT_SECONDS): resolve / scrape / analyze רצים ב-thread (asyncio.to_thread),
ו-asyncio.wait_for לא יכול לעצור thread. אחרי ה-timeout המשרה עוברת מיד למסלול ה-retry, וה-thread
ממשיך עד שהפונקציה מסיימת לבד. כל פעולת רשת בפנים מוגבלת ב-timeout משלה, אבל אין תקרה כוללת:
timeout של requests מגביל כל פעולת socket ולא את הקריאה כולה, כך שתשובה שמגיעה לאט, טיפין-טיפין,
יכולה להחזיק את ה-thread הרבה מעבר ל-*_TIMEOUT_SECONDS. זה בטוח כל עוד ה-thread לא נוגע ב-DB:
רק ה-coroutine כותב, והתוצאה המאוחרת נזרקת (tests/test_worker_timeout.py). מי שמוסיף כתיבה ל-DB מתוך resolve / scrape / analyze שובר את זה.

בוטים: notifier_worker רץ רק כשבוט מוגדר (services/notifier.py). כל צעד שעבד בצינור מעיר
אותו (NOTIFY_SIGNAL), והוא שולח ציון למי ששלח את המשרה מהבוט כשהמשרה מגיעה למצב סופי.

משרות נבחרות (T61): discovery_worker סורק פעם ביום לוחות של חברות במעקב (services/discovery.py) ומכניס מעט
משרות לצינור עם source='discovery'. כאן הן מטופלות כמו כל משרה, אחרי המשרות של המשתמש (fetch_next_job).
"""
import asyncio
import logging
import os
import time
from typing import Callable, Dict, Optional, Tuple

from db.discovery_repository import prune_postings, seconds_until_due
from db.jobs_repository import (
    auto_archive_old_applications,
    auto_archive_stale_feed_jobs,
    delete_archived_older_than,
    fail_or_retry,
    fetch_next_job,
    find_existing_job,
    finish_analysis,
    finish_scrape,
    get_api_usage,
    increment_api_usage,
    mark_failed,
    move_job_notifications,
    pending_retry_times,
    prune_inbound_messages,
    requeue_in_progress,
    requeue_job,
    reset_stuck_jobs,
    update_job_after_resolution,
)
from scraper_service.resolvers import (
    ResolveError,
    URLResolver,
    hiremetech_token_status,
    is_hiremetech,
)
from scraper_service.utils import failure_message, is_transient_failure
from services import discovery
from services.profile_service import get_profile
from services.link_extractor import normalize_job_url
from services.notifier import NOTIFY_SIGNAL, enabled_channels, send_pending_notifications
from workers.queue_signal import IdleWaiter, notify, notify_at
from workers.rate_limiter import AIRateLimiter, ModelPool

# טיפול גמיש בייבוא מנועים
try:
    from engine import (
        JobAnalyzer,
        ModelOverloadedError,
        ModelUnavailableError,
        RateLimitError,
        TransientAIError,
        configured_models,
        merge_second_check,
    )
    from scraper_service.scraper import Scraper
except ImportError:
    from src.engine import (
        JobAnalyzer,
        ModelOverloadedError,
        ModelUnavailableError,
        RateLimitError,
        TransientAIError,
        configured_models,
        merge_second_check,
    )
    from src.scraper_service.scraper import Scraper

logger = logging.getLogger("Workers")

RESOLVE_TIMEOUT_SECONDS = 60
# Jina (עד 25 שניות, לפעמים פעמיים) + Playwright (עד ~45) - 60 לא הספיק כש-Jina איטי
SCRAPE_TIMEOUT_SECONDS = 90
AI_TIMEOUT_SECONDS = 150  # עד 2 בקשות (retry על סכמה) של עד 60 שניות כל אחת
LOOP_ERROR_MAX_BACKOFF = 60
# מודל שהחזיר 404 (הוסר / לא קיים) מושבת לזמן הזה, והשרשרת ממשיכה לבא
MODEL_UNAVAILABLE_SECONDS = 6 * 60 * 60


def max_attempts() -> int:
    try:
        return max(1, int(os.getenv("MAX_JOB_ATTEMPTS") or 3))
    except ValueError:
        return 3


# --- מצב ה-workers (ל-/api/health) ---

_state: Dict[str, dict] = {}
_tasks: Dict[str, asyncio.Task] = {}
ai_pool: ModelPool = None  # נוצר ב-ai_worker (צריך את שמות המודלים)


def _touch(name: str, **fields) -> None:
    entry = _state.setdefault(name, {"jobs": 0, "last_job_at": None, "last_error": None})
    entry.update(fields)


def ai_availability() -> dict:
    """
    לדשבורד: אם תור ה-AI מחכה למודל (מכסה / 429 / 503) - עד מתי, ולמה. זה הזמן שבו התור ימשיך:
    המודל הראשי חוזר, או שעוברים למודל גיבוי אחרי שעה.
    paused_until=None = אפשר לנתח עכשיו (או שה-worker עוד לא עלה).
    """
    if not ai_pool:
        return {"paused_until": None, "reason": None}
    until = ai_pool.next_available_at()
    if not until:
        return {"paused_until": None, "reason": None}
    return {"paused_until": until.isoformat(), "reason": ai_pool.primary()[1].pause_reason}


def workers_status() -> dict:
    """לכל worker: האם המשימה חיה, כמה משרות טופלו, מתי לאחרונה, שגיאה אחרונה."""
    out = {}
    names = ["resolver_worker", "scrape_worker", "ai_worker", "discovery_worker", "maintenance_worker"]
    if "notifier_worker" in _tasks:  # רק כשבוט מוגדר
        names.append("notifier_worker")
    for name in names:
        task = _tasks.get(name)
        out[name] = {
            "running": bool(task and not task.done()),
            **_state.get(name, {}),
        }
    if ai_pool:
        out["ai_worker"]["models"] = ai_pool.status()
    return out


async def _retry_later(job_id: int, retry_status: str, failed_status: str, error: str) -> str:
    """fail_or_retry + תזמון ה-worker להתעורר כשמגיע זמן הניסיון החוזר."""
    status, not_before = await fail_or_retry(job_id, retry_status, failed_status, error, max_attempts())
    if not_before:
        notify_at(retry_status, not_before)
    return status


# --- שלב 1: פענוח קישור ---


async def resolve_next(resolver: URLResolver) -> bool:
    job = await fetch_next_job("PENDING_RESOLVE", "RESOLVING")
    if not job:
        return False
    job_id, original_url = job["id"], job["url"]
    logger.info(f"🔍 [ID {job_id}] Resolver: starting resolution for {original_url}")
    try:
        resolved_url = await asyncio.wait_for(
            asyncio.to_thread(resolver.resolve, original_url, job_id=job_id),
            timeout=RESOLVE_TIMEOUT_SECONDS,
        )
        # הקישור מאתר החברה מגיע לרוב עם utm (למשל ?utm_source=hiremetech)
        resolved_url = normalize_job_url(resolved_url) if resolved_url else original_url
        if resolved_url != original_url:
            logger.info(f"🔗 [ID {job_id}] Resolver: resolved to {resolved_url}")
            existing = await find_existing_job(resolved_url, exclude_id=job_id)
            if existing:
                logger.warning(f"🚫 [ID {job_id}] Resolver: duplicate of ID {existing['id']}")
                await mark_failed(job_id, "DUPLICATE", f"Exists as ID: {existing['id']}")
                # מי שחיכה לציון מבוט יקבל את הציון של המשרה המקורית, לא "נכשל"
                await move_job_notifications(job_id, existing["id"])
                return True
        await update_job_after_resolution(job_id, resolved_url, "WAITING_FOR_SCRAPE")
        notify("WAITING_FOR_SCRAPE")

    except asyncio.TimeoutError:
        logger.error(f"⏲️ [ID {job_id}] Resolver timeout ({RESOLVE_TIMEOUT_SECONDS}s) for {original_url}")
        if is_hiremetech(original_url):
            await update_job_after_resolution(
                job_id, original_url, "WAITING_FOR_SCRAPE",
                note="HireMeTech: הפענוח לקח יותר מדי זמן (נותח לפי הדף הציבורי, בלי שם החברה)",
            )
            notify("WAITING_FOR_SCRAPE")
        else:
            await _retry_later(job_id, "PENDING_RESOLVE", "FAILED_RESOLVE",
                                f"Timeout ({RESOLVE_TIMEOUT_SECONDS}s) בפענוח הקישור")
    except ResolveError as e:
        if e.public_fallback:
            # HireMeTech: התיאור ציבורי - ממשיכים לסריקת הדף עצמו (בלי שם החברה),
            # וההערה נשמרת ב-error_log כדי שהמשתמש יידע לעדכן את הטוקן
            logger.warning(f"↪️ [ID {job_id}] Resolver: {e} - scraping the public page instead")
            await update_job_after_resolution(
                job_id, original_url, "WAITING_FOR_SCRAPE",
                note=f"{e} (נותח לפי הדף הציבורי, בלי שם החברה)",
            )
            notify("WAITING_FOR_SCRAPE")
        else:
            logger.error(f"❌ [ID {job_id}] Resolver error for {original_url}: {e}")
            await mark_failed(job_id, "FAILED_RESOLVE", str(e))
    except Exception as e:
        logger.error(f"❌ [ID {job_id}] Resolver error for {original_url}: {e}")
        await _retry_later(job_id, "PENDING_RESOLVE", "FAILED_RESOLVE", str(e))
    return True


# --- שלב 2: סריקה ---


async def scrape_next(scraper: Scraper) -> bool:
    job = await fetch_next_job("WAITING_FOR_SCRAPE", "SCRAPING")
    if not job:
        return False
    job_id, url = job["id"], job["url"]
    logger.info(f"🕷️ [ID {job_id}] Scraper: starting to scrape {url}")
    try:
        trace = []
        result = await asyncio.wait_for(
            asyncio.to_thread(scraper.scrape, url, job_id=job_id, trace=trace),
            timeout=SCRAPE_TIMEOUT_SECONDS,
        )
        if result and result.get("full_description"):
            await finish_scrape(
                job_id, result["full_description"],
                company=result.get("company"), title=result.get("job_title"),
            )
            logger.info(f"✅ [ID {job_id}] Scraper: done ({result.get('source')})")
            notify("WAITING_FOR_AI")
        else:
            reasons = [a.get("reason") for a in trace]
            logger.warning(f"⚠️ [ID {job_id}] Scraper: no valid content ({reasons})")
            if is_transient_failure(reasons):
                # השירות לא ענה (timeout / 5xx / 429) - לא תשובה על הדף: ניסיון חוזר עם backoff
                await _retry_later(job_id, "WAITING_FOR_SCRAPE", "FAILED_SCRAPE",
                                   f"הסורק לא קיבל תשובה מהאתר ({', '.join(r for r in reasons if r)})")
            else:
                # תשובה סופית (משרה סגורה / התחברות / CAPTCHA) - אין טעם לנסות שוב אוטומטית
                await mark_failed(job_id, "NO_DATA", failure_message(reasons))
    except asyncio.TimeoutError:
        logger.error(f"⏲️ [ID {job_id}] Scraper timeout ({SCRAPE_TIMEOUT_SECONDS}s) for {url}")
        await _retry_later(job_id, "WAITING_FOR_SCRAPE", "FAILED_SCRAPE",
                            f"Timeout ({SCRAPE_TIMEOUT_SECONDS}s) during scraping")
    except Exception as e:
        logger.error(f"❌ [ID {job_id}] Scraper error for {url}: {e}")
        await _retry_later(job_id, "WAITING_FOR_SCRAPE", "FAILED_SCRAPE", str(e))
    return True


# --- שלב 3: ניתוח AI ---


# ציון סופי מכאן ומעלה מקבל בדיקה שנייה (T52): ציון גבוה שגוי הוא הטעות היקרה
SECOND_CHECK_MIN_SCORE = 70
# המודל של הבדיקה השנייה (צריך להיות בשרשרת). None / לא זמין -> המודל הראשי.
# מודל שהוגדר כאן במפורש הוא בודק שני לגיטימי: התוצאה לא provisional, אם הניתוח הראשון של המודל הראשי.
# מודל אחר מהשרשרת לעולם לא מחליף את הראשי בבדיקה השנייה
SECOND_CHECK_MODEL: Optional[str] = None

# ניתוח ראשון שמחכה לבדיקה שנייה: job_id -> (טביעת אצבע של הקלט, הניתוח). בזיכרון בלבד: אחרי הפעלה
# מחדש המשרה פשוט מנותחת מההתחלה
_awaiting_second_check: Dict[int, Tuple[int, dict]] = {}


class _ModelPaused(Exception):
    """המודל לא זמין (429 / 503 / 404) והושהה ב-limiter: המשרה חוזרת לתור, בלי לספור ניסיון."""


async def _run_analysis(analyzer, limiter, resume: str, context: str, job: dict) -> dict:
    """בקשת ניתוח אחת, דרך ה-limiter. שגיאה של המשרה / התשובה עולה כמו שהיא."""
    tag = f"[ID {job['id']}] AI ({analyzer.model_name})"
    await limiter.record_request()
    try:
        result = await asyncio.wait_for(
            asyncio.to_thread(analyzer.analyze, resume, context, job),
            timeout=AI_TIMEOUT_SECONDS,
        )
    except RateLimitError as e:
        until = limiter.on_rate_limited(e)
        logger.warning(f"⏸️ {tag}: Gemini quota hit, paused until {until.isoformat()}")
        raise _ModelPaused from e
    except ModelOverloadedError as e:
        # 503 "model overloaded": עומס אצל Google, לא בעיה של המשרה
        until = limiter.on_overloaded()
        logger.warning(f"⏸️ {tag}: {e}, paused until {until.isoformat()}")
        raise _ModelPaused from e
    except ModelUnavailableError as e:
        until = limiter.on_missing(MODEL_UNAVAILABLE_SECONDS, f"model unavailable: {e}"[:200])
        logger.error(f"🚫 {tag}: {e} - model disabled until {until.isoformat()}")
        raise _ModelPaused from e
    except asyncio.TimeoutError:
        raise TransientAIError(f"AI Timeout ({AI_TIMEOUT_SECONDS}s)") from None
    limiter.on_success()
    return result


async def _run_second_check(pool: ModelPool, resume: str, context: str, job: dict) -> dict:
    """ניתוח שני: SECOND_CHECK_MODEL אם הוא בשרשרת וזמין, אחרת המודל הראשי."""
    primary = pool.primary()
    dedicated = [m for m in pool.members if m[0].model_name == SECOND_CHECK_MODEL and m is not primary]
    for analyzer, limiter in dedicated:
        if await limiter.try_acquire():
            try:
                return await _run_analysis(analyzer, limiter, resume, context, job)
            except _ModelPaused:
                pass
    analyzer, limiter = primary
    if not await limiter.try_acquire():
        raise _ModelPaused
    return await _run_analysis(analyzer, limiter, resume, context, job)


async def analyze_next(pool: ModelPool) -> bool:
    # ממתינים למודל *לפני* שלוקחים משרה, כדי שלא תישאר ב-ANALYZING בזמן ההמתנה
    analyzer, limiter = await pool.acquire()
    is_backup = not pool.is_primary(limiter)
    job = await fetch_next_job("WAITING_FOR_AI", "ANALYZING")
    if not job:
        return False
    job_id, url = job["id"], job.get("url", "No URL")
    logger.info(f"🧠 [ID {job_id}] AI ({analyzer.model_name}): starting analysis for {url}")

    resume = await get_profile("resume")
    context = await get_profile("context")
    if not resume:
        await _retry_later(job_id, "WAITING_FOR_AI", "FAILED_ANALYSIS",
                            "אין קורות חיים בפרופיל - הוסף אותם בלשונית הפרופיל")
        return True

    # משרה שנערכה (או פרופיל שהשתנה) בזמן ההמתנה לבדיקה השנייה מנותחת מההתחלה
    key = hash((job["full_description"], job["company"], job["job_title"], resume, context))
    saved_key, first = _awaiting_second_check.pop(job_id, (None, None))
    if saved_key != key:
        first = None
    try:
        if first is None:
            first = await _run_analysis(analyzer, limiter, resume, context, job)
            first = {**first, "provisional": is_backup, "second_check": None, "ready_to_apply": False}
        elif is_backup:
            # שעה בלי המודל הראשי, או שהוא הוסר (404): שומרים את הניתוח שלו כמו שהוא, בלי בדיקה שנייה
            first["provisional"] = True
        result = first
        if not first["provisional"] and first["suitability_score"] >= SECOND_CHECK_MIN_SCORE:
            second = await _run_second_check(pool, resume, context, job)
            result = merge_second_check(first, {**second, "provisional": False})
    except _ModelPaused:
        if first:
            _awaiting_second_check[job_id] = (key, first)
        await requeue_job(job_id, "WAITING_FOR_AI")
        return True
    except Exception as e:  # TransientAIError / InvalidAIResponse / AIError
        logger.error(f"❌ [ID {job_id}] AI error: {e}")
        if not first or job["retry_count"] + 1 < max_attempts():
            if first:
                _awaiting_second_check[job_id] = (key, first)
            await _retry_later(job_id, "WAITING_FOR_AI", "FAILED_ANALYSIS", str(e))
            return True
        # הבדיקה השנייה נכשלה בכל הניסיונות, אבל יש ניתוח ראשון תקין
        result = {**first, "provisional": True}

    if (await get_profile("resume"), await get_profile("context")) != (resume, context):
        # הציון חושב מול פרופיל ישן: מתחילים מחדש מול החדש. חוזר רק אם הפרופיל השתנה שוב
        logger.info(f"↩️ [ID {job_id}] AI: the profile changed during the analysis - job back in queue")
        await requeue_job(job_id, "WAITING_FOR_AI")
        return True

    await finish_analysis(job_id, result)
    logger.info(
        f"✨ [ID {job_id}] AI: {result.get('suitability_score')} - {result.get('job_title')} @ {result.get('company')}"
        f" (provisional={result['provisional']}, second_check={result['second_check']})"
    )
    return True


# --- לולאת worker משותפת ---


async def _run_loop(name: str, status: str, step: Callable) -> None:
    idle = IdleWaiter(status)
    error_backoff = 1.0
    while True:
        try:
            worked = await step()
            error_backoff = 1.0
        except asyncio.CancelledError:
            raise
        except Exception as e:
            # למשל ה-DB נפל / Neon התנתק: לא מפילים את ה-worker
            logger.exception(f"❌ {name}: loop error, retrying in {error_backoff:.0f}s: {e}")
            _touch(name, last_error=f"{type(e).__name__}: {e}"[:300])
            await asyncio.sleep(error_backoff)
            error_backoff = min(error_backoff * 2, LOOP_ERROR_MAX_BACKOFF)
            continue
        if worked:
            _touch(name, jobs=_state.get(name, {}).get("jobs", 0) + 1, last_job_at=time.time())
            idle.reset()
            notify(NOTIFY_SIGNAL)  # אולי משרה של בוט הגיעה למצב סופי (בלי בוט: אף אחד לא מחכה)
        else:
            await idle.wait()


async def resolver_worker():
    logger.info("🔍 Resolver Worker started")
    resolver = URLResolver()  # בלי ה-Scraper הכבד
    token = hiremetech_token_status(resolver.hireme_token)
    if not token["configured"] or token["expired"]:
        logger.warning(
            f"⚠️ HireMeTech token {'missing' if not token['configured'] else 'expired at ' + token['expires_at']}"
            " - HireMeTech jobs will be analyzed from the public page, without the company name"
        )
    await _run_loop("resolver_worker", "PENDING_RESOLVE", lambda: resolve_next(resolver))


async def scrape_worker():
    logger.info("🕷️ Scraper Worker started")
    scraper = Scraper()
    await _run_loop("scrape_worker", "WAITING_FOR_SCRAPE", lambda: scrape_next(scraper))


def build_model_pool() -> ModelPool:
    members = []
    for model in configured_models():
        limiter = AIRateLimiter(model, get_usage=get_api_usage, add_usage=increment_api_usage)
        members.append((JobAnalyzer(model), limiter))
    return ModelPool(members)


def shared_ai_pool() -> ModelPool:
    """ה-pool של ai_worker, גם לקריאות של משרות נבחרות (T61): מכסה אחת, והפסקה אחת לכולם."""
    global ai_pool
    if not ai_pool:  # ה-worker עוד לא עלה
        ai_pool = build_model_pool()
    return ai_pool


async def ai_worker():
    global ai_pool
    logger.info("🤖 AI Worker started")
    ai_pool = build_model_pool()
    first = ai_pool.members[0][1]
    logger.info(
        f"🤖 AI: models={[a.model_name for a, _ in ai_pool.members]}, GEMINI_RPM={first.rpm}, "
        f"GEMINI_RPD={first.rpd or 'no local cap'}"
    )
    await _run_loop("ai_worker", "WAITING_FOR_AI", lambda: analyze_next(ai_pool))


DISCOVERY_MAX_SLEEP_SECONDS = 24 * 60 * 60  # רשת ביטחון. כל שינוי מגיע דרך ה-API ומעיר מיד


async def discovery_worker():
    """
    משרות נבחרות (T61): בהפעלה, אם הגיע הזמן, ואז ישן עד המועד הבא או עד notify(discovery.SIGNAL). שאילתות
    רק בהתעוררות, כדי ש-Neon יוכל להירדם. בשירות שנרדם ההרצה קורית בהפעלה הראשונה אחרי שעבר הזמן.
    """
    logger.info("🧭 Discovery Worker started")
    name, error_backoff = "discovery_worker", 1.0
    while True:
        try:
            if await discovery.run_discovery(shared_ai_pool):
                _touch(name, jobs=_state.get(name, {}).get("jobs", 0) + 1, last_job_at=time.time(), last_error=None)
            wait = await seconds_until_due()
            error_backoff = 1.0
        except Exception as e:
            logger.exception(f"❌ {name}: loop error, retrying in {error_backoff:.0f}s: {type(e).__name__}")
            _touch(name, last_error=f"{type(e).__name__}: {e}"[:300])
            await asyncio.sleep(error_backoff)
            error_backoff = min(error_backoff * 2, LOOP_ERROR_MAX_BACKOFF)
            continue
        wait = DISCOVERY_MAX_SLEEP_SECONDS if wait is None else min(max(wait, 1.0), DISCOVERY_MAX_SLEEP_SECONDS)
        await IdleWaiter(discovery.SIGNAL, wait, wait).wait()


async def notifier_worker():
    logger.info(f"📨 Notifier Worker started (channels: {', '.join(enabled_channels())})")
    await _run_loop("notifier_worker", NOTIFY_SIGNAL, send_pending_notifications)


MAINTENANCE_INTERVAL_SECONDS = 24 * 60 * 60
DEFAULT_ARCHIVE_RETENTION_DAYS = 90
# תקרה: 100 שנה. ערך גדול יותר שבר את כל סבב התחזוקה ("timestamp out of range", ומעל 2^31-1
# שגיאת int4), כך שגם ניקוי ההודעות לא רץ.
MAX_ARCHIVE_RETENTION_DAYS = 36500


def archive_retention_days() -> int:
    """
    ARCHIVE_RETENTION_DAYS: אחרי כמה ימים בארכיון משרה נמחקת (T17, ברירת מחדל 90). הגשה לא נמחקת (T58).
    ריק / לא מוגדר -> ברירת המחדל. ערך לא תקין, 0 או שלילי -> ברירת המחדל עם אזהרה, בלי קריסה.
    מעל MAX_ARCHIVE_RETENTION_DAYS -> התקרה, עם אזהרה.
    אין "0 = כבוי": זו מחיקה, ו-0 היה יכול להתפרש גם כ"מחק מיד". לכיבוי בפועל: 36500 (100 שנה).
    """
    raw = (os.getenv("ARCHIVE_RETENTION_DAYS") or "").strip()
    if not raw:
        return DEFAULT_ARCHIVE_RETENTION_DAYS
    try:
        days = int(raw)
    except ValueError:
        days = 0
    if days < 1:
        logger.warning(
            f"Invalid ARCHIVE_RETENTION_DAYS={raw!r} (expected a positive integer), "
            f"using {DEFAULT_ARCHIVE_RETENTION_DAYS}"
        )
        return DEFAULT_ARCHIVE_RETENTION_DAYS
    if days > MAX_ARCHIVE_RETENTION_DAYS:
        logger.warning(
            f"ARCHIVE_RETENTION_DAYS={raw!r} is above the maximum, using {MAX_ARCHIVE_RETENTION_DAYS}"
        )
        return MAX_ARCHIVE_RETENTION_DAYS
    return days


# משרה בפיד שלא נגעו בה כל כך הרבה ימים עוברת לארכיון ('stale')
FEED_STALE_DAYS = 7


async def maintenance_worker(interval_seconds: float = MAINTENANCE_INTERVAL_SECONDS):
    """
    תחזוקה יומית: הגשות בלי מענה מעל 30 יום -> ghosted (לפי applied_at).
    ומשרות בארכיון יותר מ-ARCHIVE_RETENTION_DAYS ימים (ברירת מחדל 90) נמחקות, חוץ מהגשות (T58).
    רץ מיד בהפעלה ואז פעם ב-interval. בשירות שנרדם (Render חינמי) הריצה בהפעלה
    היא זו שמבטיחה שזה קורה גם כשהשרת לא היה ער 24 שעות ברצף.
    """
    logger.info("🧹 Maintenance Worker started")
    while True:
        try:
            count = await auto_archive_old_applications()
            if count:
                logger.info(f"👻 Maintenance: {count} applications marked as ghosted")
            try:
                # try נפרד, לפני המחיקה: משרה שהועברה עכשיו מתחילה לספור 90 יום מעכשיו
                stale = await auto_archive_stale_feed_jobs(FEED_STALE_DAYS)
                if stale:
                    logger.info(f"🗂️ Maintenance: {stale} stale feed jobs archived")
            except Exception as e:
                logger.error(f"❌ Maintenance: stale feed archive failed: {e}")
                _touch("maintenance_worker", last_error=str(e)[:300])
            try:
                # try נפרד: כישלון במחיקה לא מדלג על ניקוי ההודעות ועל עדכון מצב ה-worker
                retention = archive_retention_days()
                deleted = await delete_archived_older_than(retention)
                logger.info(f"🗑️ Maintenance: {deleted} archived jobs older than {retention} days deleted")
            except Exception as e:
                logger.error(f"❌ Maintenance: archive retention failed: {e}")
                _touch("maintenance_worker", last_error=str(e)[:300])
            try:
                forgotten = await prune_postings()
                if forgotten:
                    logger.info(f"🧭 Maintenance: {forgotten} postings that left the boards deleted")
            except Exception as e:
                logger.error(f"❌ Maintenance: discovery cleanup failed: {e}")
                _touch("maintenance_worker", last_error=str(e)[:300])
            await prune_inbound_messages()
            _touch("maintenance_worker", last_job_at=time.time())
        except Exception as e:
            # שגיאה (למשל DB לא זמין רגעית) לא עוצרת את הלולאה - ננסה שוב בסבב הבא
            logger.error(f"❌ Maintenance error: {e}")
            _touch("maintenance_worker", last_error=str(e)[:300])
        await asyncio.sleep(interval_seconds)


# הפניות למשימות הרקע: asyncio שומר רק weak reference למשימה, ומשימה בלי הפניה
# חזקה עלולה להיאסף ע"י ה-GC באמצע ריצה (ראו התיעוד של asyncio.create_task)
_background_tasks: set = set()


async def start_background_workers():
    """
    1. משרות שנשארו "בטיפול" מהריצה הקודמת חוזרות לתור (וכל קריסה נספרת כניסיון).
    2. מפעילה את כל ה-workers כמשימות רקע.
    """
    stuck = await reset_stuck_jobs(max_attempts())
    if stuck:
        logger.warning(f"🧹 Jobs left in progress by the previous run: {stuck}")

    workers = [resolver_worker, scrape_worker, ai_worker, discovery_worker, maintenance_worker]
    if enabled_channels():
        workers.append(notifier_worker)
    for worker in workers:
        task = asyncio.create_task(worker(), name=worker.__name__)
        _tasks[worker.__name__] = task
        _background_tasks.add(task)
        task.add_done_callback(_background_tasks.discard)
        task.add_done_callback(_log_worker_exit)

    # ניסיונות חוזרים שתוזמנו לפני ההפעלה מחדש: להעיר את ה-workers בזמן
    for status, due in (await pending_retry_times()).items():
        notify_at(status, due)

    logger.info("🚀 כל ה-Workers באוויר (Resolver, Scraper, AI, Discovery, Maintenance)")


def _log_worker_exit(task: asyncio.Task) -> None:
    if task.cancelled():
        return
    if task.exception():
        logger.error(f"💀 {task.get_name()} stopped: {task.exception()!r}")


async def stop_background_workers():
    """
    כיבוי מסודר (SIGTERM - דיפלוי / שינה של Render): עוצרים את הלולאות ומחזירים לתור
    משרות שהיו באמצע, *בלי* לספור את זה כניסיון כושל.
    """
    for task in list(_background_tasks):
        task.cancel()
    if _background_tasks:
        await asyncio.gather(*_background_tasks, return_exceptions=True)
    released = await requeue_in_progress()
    if released:
        logger.info(f"↩️ Returned {released} in-progress jobs to the queue")
