# src/services/discovery.py
"""
משרות נבחרות (T61): סריקה יומית של לוחות הגיוס של חברות במעקב, ובחירה של מעט משרות לניתוח המלא.

    run_discovery(ai_pool)   # הרצה אחת, אם הגיע הזמן. נקרא מ-worker_manager.discovery_worker

1. claim_run תופס את ההרצה ב-DB. כבוי, או בלי מילים / חברות: לא קורה כלום, גם לא קריאה אחת החוצה.
2. סריקה של חברה אחרי חברה (job_boards). אחרי כל אחת נשמר מה נמצא, ולכן הרצה שנקטעה (שרת שנרדם) ממשיכה
   מהחברה הבאה. חברה שנכשלה נרשמת ולא עוצרת אחרות.
3. מיון (role_match.triage): פעם אחת ביום, עד MAX_POSTINGS מועמדות בקריאה אחת ל-Gemini. עד daily_limit
   נבחרות ליום נכנסות לתור הרגיל, אחרי המשרות של המשתמש.

הטקסט של המשרות לא מהימן: השרת פונה רק ל-hosts של הלוחות המוכרים (BoardSession), וקישור למשרה חייב להיות
ציבורי. ללוג לא נכתבים ה-ref (יש בו טוקן של Comeet), קורות החיים ותשובות ה-AI.
"""
import asyncio
import logging
import re
import time
from datetime import datetime
from typing import Callable, List, Optional, Tuple
from urllib.parse import urljoin, urlsplit

import asyncpg
import requests

from db import discovery_repository as repo
from db.jobs_repository import list_application_history, list_job_links
from engine import AIError, ModelOverloadedError, ModelUnavailableError, RateLimitError
from services import role_match
from services.job_boards import BoardRef, BoardResult, Posting, fetch_board, fetch_description, matches, parse_board_url
from services.job_fields import clean_field
from services.link_extractor import normalize_job_url
from services.profile_service import get_profile
from services.role_match import MAX_HISTORY, MAX_POSTINGS, RequestCount, RoleSuggestion, RoleSuggestions
from services.starter_boards import STARTER_BOARDS
from workers.queue_signal import notify

logger = logging.getLogger("Discovery")

SIGNAL = "DISCOVERY"  # notify(SIGNAL): שינוי בהגדרות או בחברות, או בקשה להרצה. ה-worker בודק שוב אם הגיע הזמן

BOARD_TIMEOUT_SECONDS = 240  # לוח של Workday הוא עד 20 דפים
DESCRIPTION_TIMEOUT_SECONDS = 60
DESCRIPTIONS_BUDGET_SECONDS = 300  # לכל התיאורים החסרים לפני המיון. מי שלא הספיק מדורג לפי הכותרת
AI_TIMEOUT_SECONDS = 150  # עד 2 בקשות של עד 60 שניות
MODEL_UNAVAILABLE_SECONDS = 6 * 60 * 60  # כמו ב-worker_manager: מודל שהוסר (404)

# תקרות לטקסט שמגיע מהלוח
MAX_MATCHED = 100  # משרות מתאימות לחברה, החדשות קודם. יותר מזה = מילת חיפוש רחבה מדי
MAX_TITLE, MAX_LOCATION, MAX_ID, MAX_URL, MAX_DESCRIPTION = 300, 300, 200, 2000, 30_000


class NoModel(Exception):
    """אין עכשיו מודל זמין (מכסה, עומס). retry_at = מתי כדאי לנסות שוב, אם ידוע."""

    def __init__(self, retry_at: Optional[datetime]):
        super().__init__("no Gemini model is available")
        self.retry_at = retry_at


# --- גישה ללוחות ---

_BOARD_HOSTS = {
    "boards-api.greenhouse.io", "api.lever.co", "api.eu.lever.co", "api.ashbyhq.com", "api.smartrecruiters.com",
    "www.comeet.com",
}


def _allowed(url: str) -> bool:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and parts.port in (None, 443) and (
        host in _BOARD_HOSTS or host.endswith(".myworkdayjobs.com")
    )


class _Blocked(requests.RequestException):
    """כתובת שהשרת לא פונה אליה. job_boards הופך אותה ל-reason, בלי הכתובת."""


class BoardSession(requests.Session):
    """requests.Session שפונה רק ללוחות הגיוס המוכרים, ב-https, ולא עוקב אחרי הפניה ל-host אחר."""

    def send(self, request, **kwargs):  # נקרא גם על כל הפניה
        if not _allowed(request.url):
            raise _Blocked("host is not a known job board")
        return super().send(request, **kwargs)

    def get_redirect_target(self, response):
        target = super().get_redirect_target(response)
        if target and urlsplit(urljoin(response.url, target)).hostname != urlsplit(response.url).hostname:
            raise _Blocked("redirect to another host")
        return target


_PUBLIC_HOST = re.compile(r"^(?:[\w-]+\.)+[^\W\d][\w-]+$")  # שם עם סיומת. לא IP בשום צורה, ולא localhost
_PRIVATE_SUFFIXES = (".local", ".localhost", ".internal", ".lan", ".home", ".corp")


def _public_url(url: str) -> Optional[str]:
    """הקישור למשרה, בצורה של שאר המערכת. None = לא קישור ציבורי: הסורק עלול לפתוח אותו אחר כך."""
    try:
        url = normalize_job_url(_clean(url, MAX_URL + 1))
        host = urlsplit(url).hostname or ""
    except ValueError:
        return None
    if len(url) > MAX_URL or not url.startswith(("https://", "http://")):
        return None
    return url if _PUBLIC_HOST.match(host) and not host.endswith(_PRIVATE_SUFFIXES) else None


def _clean(text: Optional[str], limit: int) -> str:
    """בלי NUL ובלי surrogates (Postgres דוחה אותם, וכל הסריקה הייתה נופלת), ועד limit תווים."""
    return (text or "").replace("\x00", "").encode("utf-8", "ignore").decode("utf-8")[:limit]


def _row(posting: Posting) -> Optional[dict]:
    """משרה מהלוח -> שורה ל-discovered_postings. None = לא שמישה."""
    external_id, url = _clean(posting.external_id, MAX_ID + 1), _public_url(posting.url)
    title = _clean(posting.title, MAX_TITLE).strip()
    if not external_id or len(external_id) > MAX_ID or not title or not url:
        return None
    return {
        "external_id": external_id, "title": title, "url": url, "published_at": posting.published_at,
        "location": _clean(posting.location, MAX_LOCATION) or None,
        "description": _clean(posting.description, MAX_DESCRIPTION) or None,
    }


def search_terms(settings: dict) -> List[str]:
    """המילים של המשתמש, ועוד ביטויי החיפוש של כיווני התפקיד שבחר."""
    chosen = [t for r in settings["role_suggestions"] if r["title"] in settings["roles"] for t in r["search_terms"]]
    return list(dict.fromkeys([*settings["include"], *chosen]))


def _country(locations: List[str]) -> Optional[str]:
    """
    סינון מדינה בצד הלוח (SmartRecruiters, Workday), רק כשכל המיקומים בישראל: אחרת הוא היה מסתיר משרות.
    בלי הסינון לוח גדול נחתך בתקרת הדפים, ולכן הוא נשאר גם כשמותר לעבוד מרחוק.
    """
    in_israel = Posting("1", "x", None, "IL", None, "", None)
    if locations and all(matches(in_israel, ["x"], [], [place], False)[0] for place in locations):
        return "IL"
    return None


def _scan(ref: BoardRef, settings: dict) -> Tuple[BoardResult, List[dict]]:
    """לוח אחד (חוסם, רץ ב-thread) -> התשובה, והמשרות המתאימות כשורות לשמירה, החדשות קודם."""
    terms = search_terms(settings)

    def wanted(posting: Posting) -> bool:
        return matches(posting, terms, settings["exclude"], settings["locations"], settings["allow_remote"])[0]

    with BoardSession() as session:
        result = fetch_board(ref, session, country=_country(settings["locations"]), keep_description=wanted)
    rows = {row["external_id"]: row for row in map(_row, filter(wanted, result.postings)) if row}
    newest = sorted(rows.values(), key=lambda r: r["published_at"].timestamp() if r["published_at"] else 0, reverse=True)
    return result, newest[:MAX_MATCHED]


async def read_board(ref: BoardRef, settings: dict) -> Tuple[BoardResult, List[dict]]:
    """לוח אחד, בלי לזרוק: כל תקלה חוזרת כ-ok=False."""
    try:
        return await asyncio.wait_for(asyncio.to_thread(_scan, ref, settings), timeout=BOARD_TIMEOUT_SECONDS)
    except asyncio.TimeoutError:
        return BoardResult(False, [], "network: timeout"), []
    except Exception as e:
        logger.error(f"❌ {ref!r}: {type(e).__name__}")  # בלי הטקסט: הוא יכול לכלול כתובת עם טוקן
        return BoardResult(False, [], f"error: {type(e).__name__}"), []


BOARD_NOT_FOUND = ("not_found", "comeet_token_missing")
EMPTY_NOTE = "הלוח ריק. ייתכן שאין עכשיו משרות, או שהקישור לא של החברה."


def board_message(result: BoardResult) -> Optional[str]:
    """מה להציג למשתמש על הקריאה האחרונה של הלוח. None = הכול תקין."""
    if result.ok:
        return EMPTY_NOTE if result.reason == "empty_unconfirmed" else None
    if result.reason in BOARD_NOT_FOUND:
        return "הלוח לא נמצא. ייתכן שהחברה עברה למערכת אחרת."
    if result.reason.startswith(("network", "http_")):
        return f"הלוח לא ענה ({result.reason})."
    return f"הלוח ענה במבנה לא צפוי ({result.reason})."


# --- ההרצה ---

# ה-DB לא זמין (גם Neon שנרדם או התחלף באמצע): אי אפשר לרשום סיום, וההרצה תימשך כשהוא יחזור
_DB_DOWN = (
    asyncpg.PostgresConnectionError, asyncpg.exceptions.OperatorInterventionError, asyncpg.InterfaceError, OSError,
)


async def run_discovery(ai_pool: Callable) -> bool:
    """
    הרצה אחת, אם הגיע הזמן. ai_pool: פונקציה שמחזירה את ModelPool, ונקראת רק כשיש מה למיין. מחזיר אם רצה.
    ה-DB נפל באמצע: החריגה עולה, הנעילה פגה אחרי חצי שעה, וההרצה ממשיכה. תקלה אחרת מסיימת את ההרצה עם error.
    """
    run = await repo.claim_run()
    if not run:
        return False
    claim, error, note = run["run_claim"], None, None
    logger.info(f"🧭 Discovery: run started (claim {claim})")
    try:
        await _scan_companies(claim, run)
        note = await _pick(claim, run, ai_pool)
    except repo.RunLost:
        logger.info("🧭 Discovery: run stopped (turned off, or taken over)")
        await repo.release_run(claim)
        return True
    except asyncio.CancelledError:
        await asyncio.shield(repo.release_run(claim))  # השרת נכבה: ההפעלה הבאה ממשיכה מיד
        raise
    except _DB_DOWN:
        raise
    except _RunError as e:
        error = str(e)
    except Exception as e:
        logger.exception(f"❌ Discovery: run failed: {type(e).__name__}")
        error = f"תקלה לא צפויה ({type(e).__name__})."
    await repo.finish_run(claim, error, note)
    logger.info(f"🧭 Discovery: run finished{f' with an error: {error}' if error else ''}")
    return True


class _RunError(Exception):
    """ההרצה לא יכולה להמשיך. הטקסט מוצג למשתמש."""


async def _scan_companies(claim: int, run: dict) -> None:
    while company := await repo.next_company(claim):
        ref = BoardRef.from_dict(company["ref"])
        result, rows = await read_board(ref, run)
        message = board_message(result)
        if result.ok:  # ref.to_dict(): אולי עם טוקן חדש של Comeet
            await repo.save_scan(claim, company["id"], ref.to_dict(), len(result.postings), rows, message)
        else:
            logger.warning(f"⚠️ Discovery: {ref!r} failed: {result.reason}")
            await repo.save_scan_failure(claim, company["id"], ref.to_dict(), message)


TRIAGED_NOTE = "המשרות של היום כבר מוינו. משרות חדשות ימוינו מחר."
NO_MODEL_NOTE = "ה-AI לא זמין עכשיו (מכסה או עומס). המשרות מחכות להרצה הבאה."


async def _pick(claim: int, run: dict, ai_pool: Callable) -> Optional[str]:
    """מיון המועמדות והכנסת הנבחרות לתור. מחזיר הערה למשתמש, או None."""
    await repo.mark_duplicates(claim)
    candidates = await repo.list_candidates(claim, MAX_POSTINGS)
    if not candidates:
        return None
    today = await repo.get_settings()
    room = today["daily_limit"] - today["selected_today"]
    if today["triaged_today"] or room < 1:
        return TRIAGED_NOTE
    resume, context = await get_profile("resume"), await get_profile("context")
    if not resume.strip():
        raise _RunError("אין קורות חיים בפרופיל, ולכן אי אפשר למיין את המשרות.")
    await _add_descriptions(claim, candidates)

    postings = [{k: c[k] for k in ("id", "title", "company", "location", "description")} for c in candidates]
    roles = [RoleSuggestion(**r) for r in run["role_suggestions"] if r["title"] in run["roles"]]
    suggestions = RoleSuggestions(roles=roles, model=run["roles_model"] or "") if roles else None
    try:
        results = await _ask(ai_pool(), role_match.triage, resume, context, postings, suggestions, room)
    except NoModel:
        return NO_MODEL_NOTE
    except (AIError, asyncio.TimeoutError) as e:
        raise _RunError(f"ה-AI לא ענה כמו שצריך ({type(e).__name__}). המשרות מחכות להרצה הבאה.") from None
    queued = await repo.apply_triage(claim, [
        {"id": r.id, "selected": r.status == "selected", "skip_reason": r.skip_reason, "chance": r.chance,
         "interest": r.interest, "career_step": r.career_step, "reason": r.blocker or r.reason}
        for r in results
    ])
    if queued:
        notify(*set(queued))
    waiting = sum(r.skip_reason in ("over_limit", "unranked") for r in results)
    return f"{waiting} משרות נוספות מחכות להרצה הבאה." if waiting else None


async def _add_descriptions(claim: int, candidates: List[dict]) -> None:
    """תיאורים שלא הגיעו עם הרשימה (Greenhouse, SmartRecruiters, Workday). בלי תיאור הדירוג הוא לפי הכותרת."""
    deadline = time.monotonic() + DESCRIPTIONS_BUDGET_SECONDS
    for c in candidates:
        if c["description"] or time.monotonic() > deadline:
            continue
        posting = Posting(c["external_id"], c["title"], c["location"], None, None, c["url"], c["published_at"])
        try:
            text = await asyncio.wait_for(
                asyncio.to_thread(_describe, BoardRef.from_dict(c["ref"]), posting), timeout=DESCRIPTION_TIMEOUT_SECONDS
            )
        except asyncio.TimeoutError:
            text = None
        c["description"] = _clean(text, MAX_DESCRIPTION) or None
        await repo.save_description(claim, c["id"], c["description"])


def _describe(ref: BoardRef, posting: Posting) -> Optional[str]:
    with BoardSession() as session:
        return fetch_description(ref, posting, session)


async def _ask(pool, call: Callable, *args):
    """
    קריאה של role_match דרך המודל הראשון שזמין עכשיו, בלי להמתין: מודל שנגמרה לו המכסה, או עמוס, מדולג
    ומושהה ב-limiter המשותף. כל הבקשות שיצאו בפועל נרשמות. אין מודל זמין -> NoModel.
    """
    for analyzer, limiter in pool.members:
        if not await limiter.try_acquire():
            continue
        count = RequestCount()
        await limiter.record_request()
        try:
            result = await asyncio.wait_for(
                asyncio.to_thread(call, *args, analyzer=analyzer, requests=count), timeout=AI_TIMEOUT_SECONDS
            )
        except RateLimitError as e:
            limiter.on_rate_limited(e)
        except ModelOverloadedError:
            limiter.on_overloaded()
        except ModelUnavailableError as e:
            limiter.on_missing(MODEL_UNAVAILABLE_SECONDS, f"model unavailable: {e}"[:200])
        else:
            limiter.on_success()
            return result
        finally:
            for _ in range(count.sent - 1):  # הראשונה כבר נרשמה, לפני השליחה
                await limiter.record_request()
    resumes = [limiter.available_at() for _, limiter in pool.members]
    raise NoModel(min((at for at in resumes if at), default=None))


# --- כיווני תפקיד ---


async def suggest_roles(ai_pool: Callable) -> None:
    """כיוונים חדשים מקורות החיים ומההגשות הקודמות, ושמירה שלהם. ValueError = אין קורות חיים, NoModel = אין מכסה."""
    resume, context = await get_profile("resume"), await get_profile("context")
    if not resume.strip():
        raise ValueError("אין קורות חיים בפרופיל. צריך להוסיף אותם קודם.")
    history = await list_application_history(MAX_HISTORY)
    found = await _ask(ai_pool(), role_match.suggest_roles, resume, context, history)
    await repo.save_role_suggestions([r.model_dump() for r in found.roles], found.model)


# --- הצעת חברות ---

_BOARD_URLS = {
    "greenhouse": "https://boards.greenhouse.io/{slug}", "lever": "https://jobs.{region}lever.co/{slug}",
    "ashby": "https://jobs.ashbyhq.com/{slug}", "smartrecruiters": "https://careers.smartrecruiters.com/{slug}",
    "comeet": "https://www.comeet.com/jobs/{slug}/{uid}", "workday": "https://{host}/{site}",
}


def board_url(ref: BoardRef) -> str:
    """קישור לדף המשרות של החברה, ש-parse_board_url מבין. הטוקן של Comeet לא נכלל."""
    region = f"{ref.extra['region']}." if ref.extra.get("region") else ""
    return _BOARD_URLS[ref.platform].format(**{**ref.extra, "slug": ref.slug, "region": region})


def default_name(ref: BoardRef) -> str:
    """שם לחברה מתוך הקישור: noma_security -> Noma Security. רישיות שכבר קיימת לא משתנה."""
    name = " ".join(re.split(r"[\s_-]+", ref.slug)).strip()
    return name.title() if name.islower() else name


MAX_SUGGESTED = 50


async def suggest_companies() -> dict:
    """חברות להוסיף: from_jobs מהקישורים של המשרות הקיימות (הנפוצות קודם), ו-starter. בלי מה שכבר במעקב."""
    tracked = {c["board_key"] for c in await repo.list_companies()}
    found: dict = {}
    for job in await list_job_links():
        ref = parse_board_url(job["url"]) or parse_board_url(job["source_url"])
        if not ref or ref.key in tracked:
            continue
        entry = found.setdefault(ref.key, {
            "name": None, "platform": ref.platform, "url": board_url(ref), "jobs_count": 0, "best_score": None,
            "applied": False, "fallback": default_name(ref),
        })
        entry["name"] = entry["name"] or clean_field(job["company"])
        entry["jobs_count"] += 1
        entry["applied"] = entry["applied"] or job["applied"]
        if job["score"] is not None:
            entry["best_score"] = max(job["score"], entry["best_score"] or 0)
    from_jobs = [{**e, "name": e["name"] or e["fallback"]} for e in found.values()]
    from_jobs.sort(key=lambda e: (e["jobs_count"], e["best_score"] or 0), reverse=True)
    starter = [
        {**board, "platform": ref.platform}
        for board in STARTER_BOARDS if (ref := parse_board_url(board["url"])) and ref.key not in tracked
    ]
    return {"from_jobs": from_jobs[:MAX_SUGGESTED], "starter": starter}
