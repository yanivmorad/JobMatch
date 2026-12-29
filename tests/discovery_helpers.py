"""עזרים לבדיקות של משרות נבחרות (T61): לוחות, triage ו-pool מזויפים. בלי רשת ובלי Gemini."""
from datetime import datetime, timedelta, timezone

from db import discovery_repository as repo
from services import discovery
from services.job_boards import BoardResult, Posting
from services.profile_service import set_profile
from services.role_match import TriageResult
from workers.rate_limiter import AIRateLimiter, ModelPool

NOW = datetime.now(timezone.utc)
DEFAULT_TEXT = "Title: job\n\nאחריות על לקוחות עסקיים"


def posting(external_id, title="Customer Success Manager", *, company="acme", days_ago=1, text=DEFAULT_TEXT, url=None,
            location="Tel Aviv", country="IL"):
    return Posting(external_id, title, location, country, None, url or f"https://jobs.lever.co/{company}/{external_id}",
                   NOW - timedelta(days=days_ago), text)


class Boards:
    """fetch_board מזויף. boards: slug -> רשימת משרות / סיבת כישלון / חריגה. calls = ה-slugs שנקראו, לפי הסדר."""

    def __init__(self, monkeypatch, **boards):
        self.boards, self.calls, self.described = boards, [], []
        monkeypatch.setattr(discovery, "fetch_board", self._fetch)
        monkeypatch.setattr(discovery, "fetch_description", self._describe)
        self.texts = {}

    def _fetch(self, ref, session, country=None, keep_description=None):
        self.calls.append(ref.slug)
        board = self.boards[ref.slug]
        if isinstance(board, BaseException):
            raise board
        if isinstance(board, str):
            return BoardResult(False, [], board)
        for p in board:
            if not keep_description(p):
                p.description = None
        return BoardResult(True, list(board), "ok" if board else "empty")

    def _describe(self, ref, wanted, session):
        self.described.append(wanted.external_id)
        return self.texts.get(wanted.external_id)


class Triage:
    """triage מזויף: verdicts: כותרת -> skip_reason (ברירת מחדל: נבחרת, עד limit). error: חריגה במקום תשובה."""

    def __init__(self, monkeypatch, verdicts=None, error=None, sent=1):
        self.verdicts, self.error, self.sent, self.calls = verdicts or {}, error, sent, []
        monkeypatch.setattr(discovery.role_match, "triage", self._triage)

    def _triage(self, resume, context, postings, roles=None, limit=10, *, analyzer=None, requests=None):
        self.calls.append({"titles": [p["title"] for p in postings], "postings": postings, "limit": limit, "roles": roles,
                           "model": analyzer.model_name})
        requests.sent += self.sent
        if self.error:
            raise self.error
        out, chosen = [], 0
        for p in postings:
            skip = self.verdicts.get(p["title"])
            if skip is None:
                skip = "over_limit" if chosen >= limit else None
                chosen += skip is None
            status = "selected" if skip is None else "unranked" if skip == "unranked" else "not_selected"
            out.append(TriageResult(
                id=p["id"], status=status, skip_reason=skip, chance=70, interest=60, career_step="parallel",
                reason="מתאימה", blocker="נדרשת גרמנית" if skip == "blocker" else None, model="m",
            ))
        return out


class Analyzer:
    def __init__(self, model_name="gemini-test"):
        self.model_name = model_name


class Usage:
    """מונה הקריאות של ה-limiter, כמו api_usage ב-DB."""

    def __init__(self):
        self.count = 0

    async def add(self, day, model):
        self.count += 1
        return self.count


def ai_pool(*models, usage=None):
    members = [
        (Analyzer(m), AIRateLimiter(m, rpm=0, rpd=0, add_usage=(usage or Usage()).add)) for m in models or ("gemini-test",)
    ]
    return ModelPool(members)


async def track(raw_conn, *slugs, platform="lever"):
    """חברות במעקב, כאילו נוספו מזמן (אחרי ההמתנה של SETTLE). מחזיר slug -> id."""
    ids = {}
    for slug in slugs:
        ref = {"platform": platform, "slug": slug, "extra": {}}
        saved = await repo.add_company(slug.title(), ref, f"{platform}:{slug}", 0, None, 60)
        ids[slug] = saved["company"]["id"]
    await raw_conn.execute("UPDATE tracked_companies SET last_ok_at = NULL; UPDATE discovery_settings SET changed_at = NULL")
    return ids


async def ready(raw_conn, *slugs, **settings):
    """הכול מוכן להרצה: קורות חיים, הגדרות וחברות."""
    await set_profile("resume", "ניסיון: מנהל לקוחות, 4 שנים")
    await repo.update_settings({"enabled": True, "include": ["Customer Success"], **settings})
    return await track(raw_conn, *(slugs or ("acme",)))


async def settle(raw_conn):
    """כאילו עברו 10 דקות מהשינוי האחרון בהגדרות."""
    await raw_conn.execute("UPDATE discovery_settings SET changed_at = NULL")


async def pass_time(raw_conn, hours):
    """כאילו עברו כך וכך שעות מאז ההרצה (וגם מהמיון)."""
    await raw_conn.execute(
        """
        UPDATE discovery_settings SET run_started_at = run_started_at - make_interval(hours => $1),
            run_finished_at = run_finished_at - make_interval(hours => $1), run_lock_at = run_lock_at - make_interval(hours => $1),
            last_triage_at = last_triage_at - make_interval(hours => $1), changed_at = changed_at - make_interval(hours => $1)
        """,
        hours,
    )
    await raw_conn.execute(
        "UPDATE tracked_companies SET last_scan_at = last_scan_at - make_interval(hours => $1), "
        "last_ok_at = last_ok_at - make_interval(hours => $1)", hours)
    await raw_conn.execute(
        "UPDATE discovered_postings SET decided_at = decided_at - make_interval(hours => $1), "
        "last_seen_at = last_seen_at - make_interval(hours => $1), first_seen_at = first_seen_at - make_interval(hours => $1)", hours)


async def states(raw_conn) -> dict:
    rows = await raw_conn.fetch("SELECT external_id, state, skip_reason FROM discovered_postings ORDER BY external_id")
    return {r["external_id"]: (r["state"], r["skip_reason"]) for r in rows}
