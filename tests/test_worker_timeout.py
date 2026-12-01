"""
T14 / F13: מה קורה כש-asyncio.wait_for סביב asyncio.to_thread נגמר ב-timeout.

asyncio לא יכול לעצור thread: אחרי ה-timeout הפונקציה (resolve / scrape / analyze) ממשיכה
לרוץ ברקע עד שהיא מסיימת לבד. הבדיקות כאן מאמתות מול DB בדיקות שלמרות זאת:
1. המשרה לא נשארת בסטטוס ביניים (RESOLVING / SCRAPING / ANALYZING) ועוברת למסלול ה-retry.
2. התוצאה המאוחרת של ה-thread לא נכתבת על המשרה: לא מיד, וגם לא אחרי שניסיון חוזר כבר הצליח.
   (ה-thread עצמו לא נוגע ב-DB. רק ה-coroutine כותב, והוא כבר עבר למסלול ה-timeout.)

ה"שירותים" כאן מזויפים: אין קריאה ל-Gemini, Jina או HireMeTech.
"""
import asyncio
import json
import threading

import pytest

from db.jobs_repository import add_new_job, get_job_by_url
from db.postgres import get_pool
from workers import worker_manager
from workers.rate_limiter import AIRateLimiter, ModelPool

pytestmark = pytest.mark.db

SAFETY_SECONDS = 5  # שה-thread המזויף לא ייתקע לנצח אם בדיקה נכשלת באמצע

LATE_RESULT = {
    "company": "Late Corp", "job_title": "Late", "suitability_score": 1, "acceptance_probability": 1,
    "job_summary_hebrew": "x", "showstoppers": [], "gap_analysis": [], "recommendation": "לא להגיש",
    "formatted_message": "x", "url": None,
}
GOOD_RESULT = {**LATE_RESULT, "company": "Acme", "job_title": "Analyst", "suitability_score": 80}


class _SlowCall:
    """
    פונקציה חוסמת שרצה ב-thread: מחכה ל-release ואז מחזירה תוצאה. started / finished מאפשרים
    לבדיקה לראות שה-thread עדיין חי אחרי ה-timeout, ולחכות שיסיים לפני שבודקים את ה-DB.
    """

    def __init__(self, result):
        self.result = result
        self.started = threading.Event()
        self.release = threading.Event()
        self.finished = threading.Event()

    def __call__(self, *args, **kwargs):
        self.started.set()
        self.release.wait(SAFETY_SECONDS)
        self.finished.set()
        return self.result

    async def let_it_finish(self):
        self.release.set()
        assert await asyncio.to_thread(self.finished.wait, SAFETY_SECONDS)
        # אם משהו היה מחובר לתוצאה (callback על ה-future) - שירוץ לפני שבודקים
        for _ in range(5):
            await asyncio.sleep(0.01)


class _Resolver:
    def __init__(self, call):
        self.resolve = call


class _Scraper:
    def __init__(self, call):
        self.scrape = call


class _Analyzer:
    model_name = "gemini-test"

    def __init__(self, call):
        self.analyze = call


def _pool(analyzer):
    return ModelPool([(analyzer, AIRateLimiter("gemini-test", rpm=0, rpd=0))])


async def _set(url, **fields):
    pool = await get_pool()
    sets = ", ".join(f"{k} = ${i + 2}" for i, k in enumerate(fields))
    await pool.execute(f"UPDATE jobs SET {sets} WHERE url = $1", url, *fields.values())


@pytest.fixture
def short_timeouts(monkeypatch):
    for name in ("RESOLVE_TIMEOUT_SECONDS", "SCRAPE_TIMEOUT_SECONDS", "AI_TIMEOUT_SECONDS"):
        monkeypatch.setattr(worker_manager, name, 0.1)


# --- F13 עצמו: ה-thread לא נעצר ---


async def test_wait_for_does_not_stop_the_thread():
    """הממצא נכון כעובדה: אחרי TimeoutError ה-thread עדיין רץ, ומסיים רק כשהפונקציה מסיימת."""
    slow = _SlowCall("done")
    try:
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(asyncio.to_thread(slow), timeout=0.1)
        assert slow.started.wait(1)
        assert not slow.finished.is_set()  # עדיין חי אחרי ה-timeout
    finally:
        await slow.let_it_finish()
    assert slow.finished.is_set()


# --- resolver ---


async def test_resolve_timeout_retries_and_ignores_the_late_result(db, short_timeouts):
    url = "https://careers.example.com/jobs/slow-resolve"
    await add_new_job(url)
    slow = _SlowCall("https://careers.example.com/jobs/LATE")
    try:
        assert await worker_manager.resolve_next(_Resolver(slow)) is True
        row = await get_job_by_url(url)
        assert row["status"] == "PENDING_RESOLVE" and row["retry_count"] == 1
        assert row["not_before"] is not None and "Timeout" in row["error_log"]
        assert not slow.finished.is_set()  # ה-thread הישן עדיין רץ
    finally:
        await slow.let_it_finish()

    row = await get_job_by_url(url)
    assert row["status"] == "PENDING_RESOLVE" and row["retry_count"] == 1
    assert await get_job_by_url("https://careers.example.com/jobs/LATE") is None


async def test_hiremetech_resolve_timeout_moves_on_and_ignores_the_late_company_url(db, short_timeouts):
    """HireMeTech: ב-timeout ממשיכים לדף הציבורי. הקישור לאתר החברה שמגיע מאוחר לא נכתב."""
    url = "https://hiremetech.com/job/12345"
    await add_new_job(url)
    slow = _SlowCall("https://careers.example.com/jobs/LATE-COMPANY")
    try:
        await worker_manager.resolve_next(_Resolver(slow))
        row = await get_job_by_url(url)
        assert row["status"] == "WAITING_FOR_SCRAPE" and "HireMeTech" in row["error_log"]
    finally:
        await slow.let_it_finish()

    row = await get_job_by_url(url)
    assert row["status"] == "WAITING_FOR_SCRAPE" and row["url"] == url
    assert await get_job_by_url("https://careers.example.com/jobs/LATE-COMPANY") is None


# --- scraper ---


async def test_scrape_timeout_retries_and_ignores_the_late_result(db, short_timeouts, monkeypatch):
    url = "https://careers.example.com/jobs/slow-scrape"
    await add_new_job(url)
    await _set(url, status="WAITING_FOR_SCRAPE")
    slow = _SlowCall({"source": "jina", "full_description": "LATE DESCRIPTION " * 20})
    try:
        assert await worker_manager.scrape_next(_Scraper(slow)) is True
        row = await get_job_by_url(url)
        assert row["status"] == "WAITING_FOR_SCRAPE" and row["retry_count"] == 1
        assert row["not_before"] is not None and "Timeout" in row["error_log"]
        assert not slow.finished.is_set()

        # הניסיון החוזר מצליח בזמן שה-thread הישן עדיין רץ. timeout רגיל, כדי שמכונה איטית
        # (CI) לא תכשיל את הקריאה המהירה
        await _set(url, not_before=None)
        monkeypatch.setattr(worker_manager, "SCRAPE_TIMEOUT_SECONDS", 5)
        fast = _SlowCall({"source": "jina", "full_description": "GOOD DESCRIPTION " * 20})
        fast.release.set()
        assert await worker_manager.scrape_next(_Scraper(fast)) is True
        assert (await get_job_by_url(url))["status"] == "WAITING_FOR_AI"
    finally:
        await slow.let_it_finish()

    row = await get_job_by_url(url)
    assert row["status"] == "WAITING_FOR_AI"
    assert row["full_description"].startswith("GOOD DESCRIPTION")


# --- AI ---


def _analysis(row) -> dict:
    value = row["analysis_result"]
    return json.loads(value) if isinstance(value, str) else value


async def _ai_job(url):
    from services.profile_service import set_profile

    await set_profile("resume", "Full Stack Developer: React, Python, SQL")
    await add_new_job(url, manual_text="Requirements: SQL. Experience: 2 years.")


async def test_ai_timeout_retries_and_ignores_the_late_result(db, short_timeouts, monkeypatch):
    url = "https://careers.example.com/jobs/slow-ai"
    await _ai_job(url)
    assert (await get_job_by_url(url))["status"] == "WAITING_FOR_AI"
    slow = _SlowCall(LATE_RESULT)
    try:
        assert await worker_manager.analyze_next(_pool(_Analyzer(slow))) is True
        row = await get_job_by_url(url)
        assert row["status"] == "WAITING_FOR_AI" and row["retry_count"] == 1
        assert "Timeout" in row["error_log"]
        assert not slow.finished.is_set()

        await _set(url, not_before=None)
        monkeypatch.setattr(worker_manager, "AI_TIMEOUT_SECONDS", 5)  # כמו בסריקה: לא להכשיל ב-CI איטי
        fast = _SlowCall(GOOD_RESULT)
        fast.release.set()
        assert await worker_manager.analyze_next(_pool(_Analyzer(fast))) is True
        assert (await get_job_by_url(url))["status"] == "COMPLETED"
    finally:
        await slow.let_it_finish()

    row = await get_job_by_url(url)
    assert row["status"] == "COMPLETED"
    assert row["company"] == "Acme"
    assert _analysis(row)["suitability_score"] == 80


async def test_ai_timeout_without_retry_leaves_no_late_result(db, short_timeouts):
    """בלי ניסיון חוזר באמצע: ה-thread מסיים, והמשרה נשארת בתור בלי ציון."""
    url = "https://careers.example.com/jobs/slow-ai-2"
    await _ai_job(url)
    slow = _SlowCall(LATE_RESULT)
    try:
        await worker_manager.analyze_next(_pool(_Analyzer(slow)))
    finally:
        await slow.let_it_finish()

    row = await get_job_by_url(url)
    assert row["status"] == "WAITING_FOR_AI" and row["retry_count"] == 1
    assert row["analysis_result"] is None and row["company"] != "Late Corp"
